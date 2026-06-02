from flask import Flask, send_from_directory, request as flask_request, jsonify
from flask_socketio import SocketIO, emit, join_room
import os
import struct
import math
import glob
import atexit
import time
import threading
import socket


def get_lan_ips():
    """Return all non-loopback IPv4 addresses for this machine."""
    ips = []
    try:
        # Most reliable: open a UDP socket to a public address (no data sent)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(('8.8.8.8', 80))
            ips.append(s.getsockname()[0])
    except Exception:
        pass
    # Fallback: enumerate all interfaces via hostname resolution
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if ip not in ips and not ip.startswith('127.'):
                ips.append(ip)
    except Exception:
        pass
    return ips or ['<your-ip>']


def create_test_tone(path):
    """Write a 1-second 440Hz sine wave as a plain WAV file — no dependencies needed."""
    sample_rate = 44100
    duration = 1.0
    freq = 440.0
    num_samples = int(sample_rate * duration)

    samples = []
    for i in range(num_samples):
        t = i / sample_rate
        fade = min(t / 0.01, 1.0, (duration - t) / 0.01)
        val = fade * math.sin(2 * math.pi * freq * t)
        samples.append(int(val * 32767))

    data_chunk = struct.pack(f'<{num_samples}h', *samples)
    data_size = len(data_chunk)
    with open(path, 'wb') as f:
        f.write(b'RIFF')
        f.write(struct.pack('<I', 36 + data_size))
        f.write(b'WAVE')
        f.write(b'fmt ')
        f.write(struct.pack('<I', 16))
        f.write(struct.pack('<H', 1))
        f.write(struct.pack('<H', 1))
        f.write(struct.pack('<I', sample_rate))
        f.write(struct.pack('<I', sample_rate * 2))
        f.write(struct.pack('<H', 2))
        f.write(struct.pack('<H', 16))
        f.write(b'data')
        f.write(struct.pack('<I', data_size))
        f.write(data_chunk)
    print(f"[+] Created test tone: {path}")


# Track connected clients
speakers    = {}   # sid -> True
controllers = {}   # sid -> True

# Radio mode state
radio = {
    'active':      False,
    'file':        None,
    'tmp':         False,
    'volume':      0.8,
    'loop':        True,
    'start_time':  None,   # server epoch ms when radio started
    'duration_ms': None,   # client reports duration so we can loop correctly
}


app = Flask(__name__, static_folder='public', template_folder='public')
app.config['SECRET_KEY'] = 'soundrelay-secret'
app.config['MAX_CONTENT_LENGTH'] = 64 * 1024 * 1024  # 64 MB upload limit
socketio = SocketIO(app, cors_allowed_origins="*")

# Background thread: sends a tick to controllers every second while radio is active
def radio_tick_loop():
    while True:
        time.sleep(1)
        if radio["active"] and radio["start_time"]:
            now_ms      = int(time.time() * 1000)
            elapsed_ms  = now_ms - radio["start_time"]
            position_ms = elapsed_ms
            if radio["duration_ms"]:
                position_ms = elapsed_ms % radio["duration_ms"]
            socketio.emit("radio_tick", {
                "position_ms":  position_ms,
                "elapsed_ms":   elapsed_ms,
                "duration_ms":  radio["duration_ms"],
                "server_now":   now_ms,
                "start_time":   radio["start_time"],
            }, to="controllers")

AUDIO_DIR = os.path.join(os.path.dirname(__file__), 'audio-files')
TMP_DIR   = os.path.join(os.path.dirname(__file__), 'tmp-uploads')
AUDIO_EXTENSIONS = {'.mp3', '.wav', '.ogg', '.flac', '.aac', '.m4a'}

os.makedirs(AUDIO_DIR, exist_ok=True)
os.makedirs(TMP_DIR,   exist_ok=True)

# --- Clean up any leftover tmp files from a previous run ---
def _clear_tmp():
    for f in glob.glob(os.path.join(TMP_DIR, '*')):
        try:
            os.remove(f)
        except OSError:
            pass

_clear_tmp()
atexit.register(_clear_tmp)   # also clean up on normal shutdown

# Create a test tone if the audio-files folder is empty
test_tone_path = os.path.join(AUDIO_DIR, '!test-tone-440hz.wav')
if not os.path.exists(test_tone_path):
    create_test_tone(test_tone_path)

# ---------------------------------------------------------------------------
# HTTP routes
# ---------------------------------------------------------------------------

@app.route('/')
def index():
    return send_from_directory('public', 'index.html')


@app.route('/api/audio-files')
def list_audio_files():
    files = []
    # Permanent files (prefixed so they sort first)
    for root, dirs, filenames in os.walk(AUDIO_DIR):
        dirs.sort()
        for f in sorted(filenames):
            if os.path.splitext(f)[1].lower() in AUDIO_EXTENSIONS:
                rel = os.path.relpath(os.path.join(root, f), AUDIO_DIR)
                files.append({'name': rel.replace(os.sep, '/'), 'tmp': False})
    # Temporary uploads
    for f in sorted(os.listdir(TMP_DIR)):
        if os.path.splitext(f)[1].lower() in AUDIO_EXTENSIONS:
            files.append({'name': f, 'tmp': True})
    return jsonify(files)


@app.route('/api/upload', methods=['POST'])
def upload_audio():
    if 'file' not in flask_request.files:
        return jsonify({'error': 'No file part'}), 400
    file = flask_request.files['file']
    if file.filename == '':
        return jsonify({'error': 'No selected file'}), 400
    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in AUDIO_EXTENSIONS:
        return jsonify({'error': f'Unsupported format: {ext}'}), 415

    # Use just the basename to avoid path traversal
    safe_name = os.path.basename(file.filename)
    dest = os.path.join(TMP_DIR, safe_name)
    file.save(dest)
    print(f"[+] Tmp upload saved: {dest}")
    return jsonify({'name': safe_name, 'tmp': True})


@app.route('/audio-files/<path:filename>')
def serve_audio(filename):
    return send_from_directory(AUDIO_DIR, filename)


@app.route('/tmp-uploads/<path:filename>')
def serve_tmp_audio(filename):
    return send_from_directory(TMP_DIR, filename)


@app.route('/<path:filename>')
def static_files(filename):
    return send_from_directory('public', filename)


# ---------------------------------------------------------------------------
# Socket.IO events
# ---------------------------------------------------------------------------

@socketio.on('register')
def on_register(data):
    sid = flask_request.sid
    role = data.get('role')

    if role == 'speaker':
        speakers[sid] = True
        join_room('speakers')
        emit('registered', {'role': 'speaker', 'id': sid})
        emit('speaker_count', {'count': len(speakers)}, to='controllers')
        print(f"[+] Speaker connected: {sid} | Total: {len(speakers)}")
        # If radio is active, sync this new speaker immediately
        if radio['active'] and radio['file']:
            now_ms = int(time.time() * 1000)
            emit('command', {
                'type':       'radio_sync',
                'file':       radio['file'],
                'tmp':        radio['tmp'],
                'volume':     radio['volume'],
                'loop':       radio['loop'],
                'start_time': radio['start_time'],
                'server_now': now_ms,
                'duration_ms': radio['duration_ms'],
            })

    elif role == 'controller':
        controllers[sid] = True
        join_room('controllers')
        emit('registered', {'role': 'controller', 'id': sid,
                            'speakerCount': len(speakers), 'radio': radio})
        print(f"[+] Controller connected: {sid}")


@socketio.on('command')
def on_command(data):
    sid = flask_request.sid
    if sid in controllers:
        # If a stop command is issued, delete all tmp files
        if data.get('type') == 'stop':
            _clear_tmp()
            print("[*] Tmp uploads cleared on stop command")
        print(f"[CMD] {data}")
        emit('command', data, to='speakers')


@socketio.on('radio_start')
def on_radio_start(data):
    sid = flask_request.sid
    if sid not in controllers:
        return
    now_ms = int(time.time() * 1000)
    radio['active']      = True
    radio['file']        = data['file']
    radio['tmp']         = data.get('tmp', False)
    radio['volume']      = data.get('volume', 0.8)
    radio['loop']        = data.get('loop', True)
    radio['start_time']  = now_ms
    radio['duration_ms'] = data.get('duration_ms')   # may be None on first start
    payload = {
        'type':        'radio_sync',
        'file':        radio['file'],
        'tmp':         radio['tmp'],
        'volume':      radio['volume'],
        'loop':        radio['loop'],
        'start_time':  radio['start_time'],
        'server_now':  now_ms,
        'duration_ms': radio['duration_ms'],
    }
    emit('command', payload, to='speakers')
    print(f"[RADIO] Started: {radio['file']} at t={now_ms}")


@socketio.on('radio_duration')
def on_radio_duration(data):
    """Speakers report their measured duration so the server can store it for late joiners."""
    if radio['active']:
        dur = data.get('duration_ms')
        if dur and dur > 0:
            radio['duration_ms'] = dur


@socketio.on('radio_stop')
def on_radio_stop(data=None):
    sid = flask_request.sid
    if sid not in controllers:
        return
    radio['active']     = False
    radio['file']       = None
    radio['start_time'] = None
    emit('command', {'type': 'stop'}, to='speakers')
    print("[RADIO] Stopped")


@socketio.on('disconnect')
def on_disconnect(*args):
    sid = flask_request.sid
    if sid in speakers:
        del speakers[sid]
        emit('speaker_count', {'count': len(speakers)}, to='controllers')
        print(f"[-] Speaker disconnected: {sid} | Remaining: {len(speakers)}")
    elif sid in controllers:
        del controllers[sid]
        print(f"[-] Controller disconnected: {sid}")


tick_thread = threading.Thread(target=radio_tick_loop, daemon=True)
tick_thread.start()

if __name__ == "__main__":
    port = int(os.environ.get('PORT', 3000))
    lan_ips = get_lan_ips()

    print(f"\n{'='*52}")
    print(f"  SoundRelay is running!")
    print(f"{'='*52}")
    print(f"  Localhost  ->  http://localhost:{port}")
    for ip in lan_ips:
        print(f"  Network    ->  http://{ip}:{port}")
    print(f"{'-'*52}")
    print(f"  /controller.html  -- DJ controller (laptop)")
    print(f"  /speaker.html     -- speaker mode  (phone)")
    print(f"  /local.html       -- local player  (this machine)")
    print(f"{'-'*52}")
    print(f"  Internet sharing:  ngrok http {port}")
    print(f"{'='*52}\n")

    socketio.run(app, host='0.0.0.0', port=port, debug=False, allow_unsafe_werkzeug=True)