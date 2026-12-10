#!/usr/bin/env python3
"""Send AT commands to the SIM7600 and print the answers:  at.py PORT CMD [CMD...]
   e.g. at.py /dev/serial/by-id/usb-SimTech*-if04-port0 AT+CSQ AT+CPSI? AT+CGPADDR"""
import serial,sys,time
port=sys.argv[1]
s=serial.Serial(port,115200,timeout=0.5)
for cmd in sys.argv[2:]:
    s.write((cmd+'\r').encode()); time.sleep(0.3)
    end=time.time()+float(4 if 'COPS=?' not in cmd else 60); buf=b''
    while time.time()<end:
        b=s.read(4096); buf+=b
        if b'OK\r' in buf or b'ERROR' in buf: break
    print('>>',cmd,'\n',buf.decode(errors='replace').strip())
