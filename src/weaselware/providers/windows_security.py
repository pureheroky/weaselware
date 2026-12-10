"""Describe execution-policy failures without weakening Windows protection."""

from __future__ import annotations


def is_policy_block(error: OSError) -> bool:
    return getattr(error, "winerror", None) in {4551, 1260, 577}


class PolicyBlockedError(OSError):
    def __init__(self, executable: str, code: int, *, component: str = "sensor component", remedy: str = ""):
        resolution = remedy or (
            "Use a Weaselware build with trusted code signatures for the reader and its libraries, "
            "or an installation approved by your administrator."
        )
        super().__init__(
            f"Windows Application Control blocked the {component} "
            f"(error {code}). Attempted launch: {executable}. "
            "Automatic retries have stopped. "
            f"{resolution} "
            "Administrator rights and the CPU sensor driver do not remove this policy block."
        )
        self.winerror = code
        self.executable = executable
        self.component = component
        self.remedy = remedy

    def fresh(self):
        # A cached diagnostic must not retain an ever-growing traceback chain.
        return PolicyBlockedError(
            self.executable, self.winerror, component=self.component, remedy=self.remedy
        )
