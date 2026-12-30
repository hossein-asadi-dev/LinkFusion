import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'client'))
from link_quality import Quality, ack_only

q = Quality()
for second in range(12):
    for i in range(10):
        t = second + i/10
        for j in (1,2,3):
            q.sent(j,t)
            if j != 3 or second not in (2,3) or i%2:
                q.echo(j,t,t+.1)
    q.update(second+1,{1,2,3})
    if second in (3,4,5,6):
        assert q.routes.get(3) in (1,2)
    if second >= 9:
        assert not q.routes
q.update(13,{1})
assert q.routes == {2:1,3:1}
q.update(14,set())
assert not q.routes
b=bytearray(40)
b[0],b[3],b[9],b[32],b[33]=69,40,6,80,16
assert ack_only(b)
b[3]=41
assert not ack_only(b+b'x')
print('OK')
from link_quality import upload_routes
rates={1:1.9,2:1.1,3:.13}
assert upload_routes(rates,{1,2,3},{})=={3:1}
assert upload_routes(rates,{1,2,3},{1:2})=={1:2,3:2}
assert upload_routes(rates,{3},{})=={}
assert upload_routes({1:0,2:0},{1,2},{})=={}
assert upload_routes({1:0,2:1},{1,2},{})=={1:2}
assert upload_routes(rates,{1,2,3},{},(1,))=={2:1,3:1}
assert upload_routes(rates,{1,2,3},{},(1,2))=={3:1}
assert upload_routes(rates,{2,3},{},(1,))=={3:2}
assert upload_routes(rates,{1,2,3},{1:2},(1,2))=={1:2,3:2}
