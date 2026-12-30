import sys,socket,struct,threading,os
s=socket.socket()
s.settimeout(8)
s.setsockopt(socket.IPPROTO_IP,31,struct.pack('!I',int(sys.argv[1])))
s.bind((sys.argv[2],0))
s.connect((sys.argv[3],int(sys.argv[4])))
s.settimeout(None)
def feed():
 while data:=os.read(0,32768):s.sendall(data)
 s.shutdown(socket.SHUT_WR)
threading.Thread(target=feed,daemon=True).start()
while data:=s.recv(32768):sys.stdout.buffer.write(data);sys.stdout.buffer.flush()
