import signal, sys, time; sys.path.insert(0, '/s')
from unitlib import *
RQ = (b"GET /shop/item/12345?id=12345&ref=home HTTP/1.1\r\nHost: www.example.com\r\nUser-Agent: Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36\r\nReferer: https://www.example.com/shop/list?page=2\r\n\r\n")
for b, f in (('master-alloc', 'text'), ('master-alloc', 'object'), ('pr196-alloc', 'json'), ('proto-alloc', 'text'), ('proto-alloc', 'object'), ('proto-alloc', 'json')):
    if os.path.exists('/tmp/alloc.txt'): os.unlink('/tmp/alloc.txt')
    p = start(b); put(config(1, f, '/tmp/x.log')); s = socket.create_connection(('127.0.0.1', 8080))
    for i in range(3): s.sendall(RQ); s.recv(4096); time.sleep(.02)
    p.send_signal(signal.SIGQUIT); p.wait(); print(b, f, 'pool allocations and bytes per record:', open('/tmp/alloc.txt').read().split('\n')[1], '; record', len(open('/tmp/x.log').read().split('\n')[1]) + 1, 'bytes'); os.unlink('/tmp/x.log')
