from flask import Flask, Response, request
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST

app = Flask(__name__)

REQUESTS = Counter("flask_request_count", "Nombre de requêtes", ["method", "endpoint"])
LATENCY = Histogram("flask_request_duration_seconds", "Durée des requêtes", ["endpoint"])

@app.route("/")
def hello():
    with LATENCY.labels("/").time():
        REQUESTS.labels(request.method, "/").inc()
        return "Hello, Flask!"

@app.route("/metrics")
def metrics():
    return Response(generate_latest(), mimetype=CONTENT_TYPE_LATEST)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
