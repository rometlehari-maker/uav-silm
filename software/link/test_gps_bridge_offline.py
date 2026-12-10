import sys,os
sys.path.insert(0,os.path.expanduser('~/onboard/link'))
import silm_gps_bridge as b
def cs(s):
    c=0
    for ch in s: c^=ord(ch)
    return f"${s}*{c:02X}"
sent=[]
class FakeMav:
    def gps_input_send(self,*a): sent.append(a)
    def heartbeat_send(self,*a): pass
class FakeFC:
    mav=FakeMav()
    def recv_msg(self): return None
br=b.Bridge.__new__(b.Bridge); br.fc=FakeFC(); br.ep=b.Epoch(); br.last_date=None; br.verbose=False; br.sent=0; br.last_status=0; br.last_hb=0; br.last_nofix=0; br.status_path='/tmp/x.json'
lines=["GNGNS,203015.00,5926.40,N,02445.60,E,AAN,12,0.8,50.0,18.0,,","GPVTG,90.0,T,,M,10.0,N,18.5,K,A",
"GPGGA,203015.00,5926.40,N,02445.60,E,1,09,0.8,50.0,M,18.0,M,,","PQXFI,203015.0,5926.4,N,02445.6,E,50.0,2.5,4.0,0.3",
"GPRMC,203015.00,A,5926.40,N,02445.60,E,10.0,90.0,271126,,,A","GPGSA,A,3,01,02,03,04,05,06,,,,,,,1.4,0.8,1.1",
"GNGNS,203015.10,5926.40,N,02445.60,E,AAN,12,0.8,50.0,18.0,,","GPGGA,,,,,,0,,,,,,,,"]
for l in lines: br.feed(cs(l))
for s in sent: print(s)
a=sent[0]
assert a[5]==3 and abs(a[6]/1e7-59.44)<1e-6 and abs(a[7]/1e7-24.76)<1e-6 and a[17]==12
assert abs(a[12]-5.144)<0.01 and abs(a[11])<1e-6 and a[15]==2.5
assert sent[-1][5]==1
print("OK")
