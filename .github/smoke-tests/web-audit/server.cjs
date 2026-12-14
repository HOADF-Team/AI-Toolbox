const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');

const file = path.join(__dirname, 'fixture.html');
http.createServer((req, res) => {
  if (req.url !== '/' && req.url !== '/fixture.html') {
    res.writeHead(404).end('Not found');
    return;
  }
  res.writeHead(200, { 'content-type': 'text/html; charset=utf-8' });
  fs.createReadStream(file).pipe(res);
}).listen(4173, '127.0.0.1');
