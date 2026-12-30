#!/usr/bin/env python3
"""Home Assistant sensors for the route set in each Tesla's own navigation (TeslaMate -> MQTT -> HA).

Publishes retained MQTT-discovery configs that read teslamate/cars/N/active_route directly.
Run again after editing; `--remove` deletes the sensors. TeslaMate sends an "error" payload when
no route is set, which turns the sensors to unknown.
"""
import json
import subprocess
import sys

CARS = {1: ("modely", "Modely"), 2: ("model3", "Model3")}
OK = "value_json.minutes_to_arrival is defined and value_json.minutes_to_arrival is not none"
# Rounded to the minute, so HA records a change per minute at most, not one per position update.
STAMP = "(now() + timedelta(minutes={}, seconds=30)).replace(second=0, microsecond=0).isoformat()"
ATTRS = ("{% if " + OK + " %}{{ {'as_of': " + STAMP.format("0") + ", 'traffic_delay_min': value_json.traffic_minutes_delay,"
         " 'to_home': value_json.destination == 'Home' or (value_json.location is defined and value_json.location"
         " and (distance(value_json.location.latitude, value_json.location.longitude) or 99) < 0.3)} | tojson }}"
         "{% else %}{{ {'as_of': none, 'traffic_delay_min': none, 'to_home': false} | tojson }}{% endif %}")


def when_ok(expr):
    return "{% if " + OK + " %}{{ " + expr + " }}{% else %}None{% endif %}"


def configs(n, dev, name):
    topic = f"teslamate/cars/{n}/active_route"
    base = {"device": {"identifiers": [dev], "name": name}, "state_topic": topic}
    yield "eta", base | {"name": "ETA", "device_class": "timestamp", "icon": "mdi:map-clock",
                         "value_template": when_ok(STAMP.format("value_json.minutes_to_arrival")),
                         "json_attributes_topic": topic, "json_attributes_template": ATTRS}
    yield "nav_destination", base | {"name": "Nav destination", "icon": "mdi:map-marker",
                                     "value_template": when_ok("value_json.destination")}
    yield "battery_at_arrival", base | {"name": "Battery at arrival", "icon": "mdi:battery-arrow-down", "unit_of_measurement": "%",
                                        "value_template": when_ok("value_json.energy_at_arrival")}


for n, (dev, name) in CARS.items():
    for key, cfg in configs(n, dev, name):
        cfg["unique_id"] = f"{dev}_{key}"
        payload = "" if "--remove" in sys.argv else json.dumps(cfg)
        subprocess.run(["docker", "exec", "-i", "mosquitto", "mosquitto_pub", "-h", "localhost", "-r", "-s",
                        "-t", f"homeassistant/sensor/{dev}/{dev}_{key}/config"], input=payload.encode(), check=True)
        print(("removed " if not payload else "published ") + f"sensor {dev} {key}")
