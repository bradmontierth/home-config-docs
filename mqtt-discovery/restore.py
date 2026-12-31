"""Republish the saved Home Assistant definitions (retained). Same unique_id, so entity IDs do not change."""
import json, pathlib, subprocess
d = json.load(open(pathlib.Path(__file__).parent / 'restored-20261230.json'))
t = ''.join(x['topic'] + '\t' + json.dumps(x['payload']) + '\n' for x in d)
subprocess.run(['docker', 'exec', '-i', 'mosquitto', 'sh', '-c', 'while IFS="\t" read -r t p; do mosquitto_pub -h 127.0.0.1 -r -t "$t" -m "$p" </dev/null || echo "failed $t"; done'], input=t.encode(), check=True)
print('published', len(d))
