"""Turn detector scores into a verdict and a message for the user."""

from dataclasses import dataclass

AI = "ai"
UNSURE = "unsure"
HUMAN = "human"

LABELS = {
    AI: "Likely AI voice",
    UNSURE: "Not sure",
    HUMAN: "Likely human",
}

MESSAGES = {
    AI: (
        "Voice Shield: this voice sounds AI-made. Do not send money. "
        "Hang up and call the person back on the number saved in your phone."
    ),
    UNSURE: (
        "Voice Shield: we could not tell clearly. Treat this call as risky. "
        "Do not send money until you have called back on a saved number."
    ),
    HUMAN: (
        "Voice Shield: this sounds like a real person. "
        "A real person can still be a scammer, so check before sending money."
    ),
}


@dataclass(frozen=True)
class Thresholds:
    """Score is the probability that the voice is AI-made (0 to 1)."""

    ai_above: float = 0.70
    human_below: float = 0.40


def verdict_for(score: float, t: Thresholds) -> str:
    if score > t.ai_above:
        return AI
    if score >= t.human_below:
        return UNSURE
    return HUMAN


class ScoreTracker:
    """Keeps a running score for one call.

    One noisy window should not flip the answer, so we smooth the window scores
    (exponential moving average) and wait for a few windows before giving a verdict.
    """

    def __init__(self, alpha: float = 0.4, min_windows: int = 2):
        self.alpha = alpha
        self.min_windows = min_windows
        self.count = 0
        self.value: float | None = None

    def add(self, score: float) -> float:
        score = min(max(float(score), 0.0), 1.0)
        if self.value is None:
            self.value = score
        else:
            self.value = self.alpha * score + (1 - self.alpha) * self.value
        self.count += 1
        return self.value

    @property
    def ready(self) -> bool:
        return self.count >= self.min_windows
