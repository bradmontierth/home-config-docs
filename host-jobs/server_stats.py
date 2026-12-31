import os
import time
import json

data = []

def getTemperatures():
    output = os.popen('sensors').read()
    lines = output.splitlines()
    nvme_temp = None
    cpu_temps = []
    
    for line in lines:
        if 'Composite' in line:
            nvme_temp = float(line.split()[1][1:-2])  # Assumes the format "+46.9°C"
        if 'Core' in line:
            cpu_temps.append(float(line.split()[2][1:-2]))  # Assumes the format "+40.0°C"

    avg_cpu_temp = sum(cpu_temps) / len(cpu_temps) if cpu_temps else None
    return {'nvme_temp': nvme_temp, 'cpu_avg_temp': avg_cpu_temp}

def getRAMinfo():
    p = os.popen('free')
    lines = p.readlines()  # Read all lines at once
    if len(lines) > 1:
        parts = lines[1].split()
        if len(parts) >= 7:
            return {
                'total': int(parts[1]),
                'used': int(parts[2]),
                'free': int(parts[3]),
                'shared': int(parts[4]),
                'buff_cache': int(parts[5]),
                'available': int(parts[6])
            }
    return None  # Return None if there's a problem with the output



def getDiskSpace(mount_point="/"):
    p = os.popen(f"df {mount_point} --output=size,used,avail,pcent")
    i = 0
    for line in p:
        if i == 1:
            return line.split()
        i += 1

def read_cpu_times():
    with open('/proc/stat', 'r') as file:
        for line in file:
            if line.startswith('cpu '):
                return [int(x) for x in line.split()[1:]]

def calculate_cpu_usage():
    times1 = read_cpu_times()
    time.sleep(1)  # sleep for 1 second to get the next time interval
    times2 = read_cpu_times()
    
    idle1, total1 = times1[3], sum(times1)
    idle2, total2 = times2[3], sum(times2)
    
    idle = idle2 - idle1
    total = total2 - total1
    usage = (1 - idle / total) * 100
    return usage

def main():
    # Temperatures
    temps = getTemperatures()

    # CPU usage
    CPU_usage = calculate_cpu_usage()

    # RAM information
    RAM_stats = getRAMinfo()
    if RAM_stats:  # Check if RAM_stats is not None
        RAM_total = str(RAM_stats['total'])
        RAM_used = str(RAM_stats['used'])
        RAM_free = str(RAM_stats['free'])
        RAM_available = RAM_stats['available']
    else:
        # Handle case where RAM_stats is None, maybe set defaults or log an error
        RAM_total = 'N/A'
        RAM_used = 'N/A'
        RAM_free = 'N/A'
        RAM_available = 'N/A'
        print("Failed to retrieve RAM stats.")

    # Disk information for root
    DISK_stats_root = getDiskSpace("/")  # System root disk
    if DISK_stats_root:
        # Build the JSON
        data.append({
            'nvme_temp': temps['nvme_temp'],
            'cpu_avg_temp': temps['cpu_avg_temp'],
            'cpuusage': CPU_usage,
            'ramtotal': RAM_total,
            'ramused': RAM_used,
            'ramfree': RAM_free,
            'ramavailable': RAM_available,
            'disktotal_root': DISK_stats_root[0],
            'diskused_root': DISK_stats_root[1],
            'diskavail_root': DISK_stats_root[2],
            'diskperc_root': DISK_stats_root[3]
        })

        # JSON output
        json_string = json.dumps(data)
        print(json_string)
    else:
        print("Failed to retrieve disk stats for root.")

if __name__ == '__main__':
    main()

