"""Charts are rendered by trusted code from validated data specs, never by LLM-written plotting code."""

from __future__ import annotations

import base64
import io

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402


def render_chart(spec: dict) -> bytes:
    fig, ax = plt.subplots(figsize=(6.4, 3.4), dpi=130)
    labels, values = spec["labels"], [v if isinstance(v, (int, float)) else 0 for v in spec["values"]]
    if spec["kind"] == "bar":
        ax.bar(labels, values, color="#3b6ea5")
        if len(labels) > 6:
            plt.setp(ax.get_xticklabels(), rotation=45, ha="right")
    else:
        ax.plot(range(len(values)), values, color="#3b6ea5", marker="o", markersize=3)
        step = max(1, len(labels) // 8)
        ax.set_xticks(range(0, len(labels), step))
        ax.set_xticklabels(labels[::step], rotation=45, ha="right")
    ax.set_title(spec.get("title", ""), fontsize=10)
    ax.set_xlabel(spec.get("x_label", ""), fontsize=8)
    ax.set_ylabel(spec.get("y_label", ""), fontsize=8)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return buf.getvalue()


def to_data_uri(png: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png).decode()
