import secrets
import uuid

from locust import HttpUser, between, task


class Shopper(HttpUser):
    wait_time = between(1, 3)

    def on_start(self):
        self.client.headers.update({"X-Meridian": "1"})
        credentials = {
            "email": uuid.uuid4().hex + "@example.org",
            "password": secrets.token_urlsafe(24),
            "name": "Benchmark",
        }
        self.client.post("/api/auth/register", json=credentials).raise_for_status()

    @task(3)
    def catalog(self):
        self.client.get("/api/v1/discover?sort=popular")

    @task(2)
    def feed(self):
        res = self.client.post("/api/v1/recommend")
        if res.status_code == 401:
            self.client.post("/api/auth/refresh")
        elif res.status_code == 200:
            data = res.json()
            if data["items"]:
                self.client.post(
                    "/api/v1/events",
                    json={
                        "eid": str(uuid.uuid4()),
                        "kind": "click",
                        "rid": data["rid"],
                        "item": data["items"][0]["id"],
                    },
                )

    @task
    def history(self):
        self.client.get("/api/v1/history")
