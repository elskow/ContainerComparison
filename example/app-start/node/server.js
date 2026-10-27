const http = require("http");
const port = process.env.PORT || 5682;

const server = http.createServer((req, res) => {
  const n = Number(req.url.split("=")[1]) || 10;

  const fib = (k) => (k < 2 ? k : fib(k - 1) + fib(k - 2));

  const body = JSON.stringify({
    fib: fib(n),
    ts: Date.now(),
    path: req.url,
  });

  res.writeHead(200, { "Content-Type": "application/json" });
  res.end(body);
});

server.listen(port, () => console.log("listening on", port));
