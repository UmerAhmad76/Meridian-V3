"""CPU training. Serving uses exported matrices without importing torch."""

import os

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F


class Tower(nn.Module):
    def __init__(self, d):
        super().__init__()
        self.hidden = nn.Linear(d, d, bias=False)
        self.out = nn.Linear(d, d, bias=False)
        nn.init.eye_(self.hidden.weight)
        nn.init.eye_(self.out.weight)

    def forward(self, x):
        return F.normalize(self.out(torch.tanh(self.hidden(x))), dim=-1)

    def export(self):
        return torch.stack([self.hidden.weight.T, self.out.weight.T]).detach().numpy()


def optimize(examples, d, epochs):
    torch.manual_seed(71)
    torch.set_num_threads(int(os.getenv("TRAIN_THREADS", "1")))
    a, b = Tower(d), Tower(d)
    opt = torch.optim.AdamW([*a.parameters(), *b.parameters()], lr=0.002)
    X, Y = [torch.tensor(np.stack(v), dtype=torch.float32) for v in zip(*examples)]
    losses = []
    for _ in range(epochs):
        total = 0.0
        for ids in torch.randperm(len(X)).split(128):
            logits = a(X[ids]) @ b(Y[ids]).T * 6
            # Equivalent items in a batch are positives for the same query.
            _, inverse = torch.unique(Y[ids], dim=0, return_inverse=True)
            same = inverse[:, None] == inverse[None, :]
            labels = same.float() / same.sum(1, keepdim=True)
            loss = F.cross_entropy(logits, labels)
            opt.zero_grad()
            loss.backward()
            opt.step()
            total += loss.item() * len(ids)
        losses.append(round(total / len(X), 6))
    return a.export(), b.export(), losses


def track(w, version, root):
    os.environ.setdefault("GIT_PYTHON_REFRESH", "quiet")
    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    import mlflow

    path = root / "runtime" / "mlruns"
    path.mkdir(exist_ok=True, parents=True)
    mlflow.set_tracking_uri(
        os.environ.get("MLFLOW_TRACKING_URI", path.resolve().as_uri())
    )
    mlflow.set_experiment("Meridian retrieval")
    with mlflow.start_run(run_name=f"towers-v{version}") as r:
        mlflow.log_params(
            {
                "version": version,
                "training_pairs": w["pairs"],
                "epochs": len(w["loss"]),
                "dimensions": 96,
                "framework": "PyTorch",
            }
        )
        for i, value in enumerate(w["loss"]):
            mlflow.log_metric("contrastive_loss", value, step=i + 1)
        mlflow.log_dict(w, "weights.json")
        return r.info.run_id
