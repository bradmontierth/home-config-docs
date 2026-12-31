"""Garage car checks and beelink stats (moved from Node-RED :1881, 2026-12-31). Runs as the user service host-watch.
garageopen/big|small -> garage_car_check.py, which answers on garage_check/*. Every minute: beelink stats on pi/metrics/beelink, stored by the
"Device Monitoring" tab on the main Node-RED. HOSTWATCH_TEST=1 listens on test/garageopen/* and does a dry run."""
import json, os, subprocess, threading, time
from pathlib import Path
import paho.mqtt.client as mqtt
HERE = Path(__file__).resolve().parent; TEST = bool(os.environ.get('HOSTWATCH_TEST')); P = 'test/' if TEST else ''
CMD = ['/home/pi/scripts/deepstack_env/bin/python', '/home/pi/scripts/garage_car_check.py', *(['--dry-run'] if TEST else []), '--bay']; BAY = {P + 'garageopen/big': 'right', P + 'garageopen/small': 'left'}
def look(bay):
    t = time.time()
    try: rc = subprocess.run(CMD + [bay], timeout=120).returncode
    except subprocess.TimeoutExpired: rc = 'timeout'
    print(f'car check {bay}: exit {rc}, {time.time() - t:.1f} s', flush=True)
def connected(c, u, flags, reason, props): print('mqtt', reason, flush=True); c.subscribe([(t, 1) for t in BAY])
def message(c, u, m):
    if not m.retain: print('garage', m.topic, flush=True); threading.Thread(target=look, args=(BAY[m.topic],), daemon=True).start()
c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id='host-watch' + ('-test' if TEST else '')); c.on_connect, c.on_message = connected, message
c.connect_async('192.168.10.217', 1883, 60); c.loop_start()
while True:
    try: c.publish(P + 'pi/metrics/beelink', json.dumps(json.loads(subprocess.run(['/usr/bin/python3', str(HERE / 'server_stats.py')], capture_output=True, text=True, timeout=30).stdout)[0]))
    except Exception as e: print('stats:', type(e).__name__, e, flush=True)
    time.sleep(60 - time.time() % 60)
