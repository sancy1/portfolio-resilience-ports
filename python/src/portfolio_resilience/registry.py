"""Policy registry: name resolution, cloning, validate-once warnings.

Port of Portfolio.Resilience.Implementation.ResiliencePolicyRegistry.
"""

from __future__ import annotations

from typing import Callable, Dict, List, Optional, Set

from .options import PolicyDefinition, ResilienceOptions

_RESERVED_PREFIXES = ("resilience.", "portfolio.", "_internal.")


class ResiliencePolicyRegistry:
    """Resolves PolicyDefinitions by name (case-insensitive).

    Unknown names resolve to a clone of ``DefaultPolicy`` with ``Name``
    overridden to the requested name. Validation warnings fire once per
    policy name on first resolve.
    """

    def __init__(
        self,
        options: Optional[ResilienceOptions] = None,
        warn: Optional[Callable[[str], None]] = None,
    ) -> None:
        self._options = options or ResilienceOptions()
        self._warn = warn
        self._validated: Set[str] = set()
        self._reserved_warned: Set[str] = set()

    def resolve(self, policy_name: str) -> PolicyDefinition:
        if not policy_name or not policy_name.strip():
            raise ValueError("policy_name must not be null or whitespace")
        if len(policy_name) > 200:
            raise ValueError("policy_name must not exceed 200 characters")

        self._warn_reserved_once(policy_name)

        lowered = policy_name.lower()
        defined = self._find_policy(policy_name)
        if defined is not None:
            definition = defined.clone()
        else:
            definition = self._options.default_policy.clone()
            definition.name = policy_name

        self._validate_once(policy_name, definition)
        return definition

    @property
    def known_policies(self) -> List[str]:
        return list(self._options.policies.keys())

    # ------------------------------------------------------------------

    def _find_policy(self, policy_name: str) -> Optional[PolicyDefinition]:
        # Case-insensitive lookup.
        for key, value in self._options.policies.items():
            if key.lower() == policy_name.lower():
                return value
        return None

    def _warn_reserved_once(self, policy_name: str) -> None:
        if self._warn is None:
            return
        lowered = policy_name.lower()
        if not any(lowered.startswith(p) for p in _RESERVED_PREFIXES):
            return
        if lowered in self._reserved_warned:
            return
        self._reserved_warned.add(lowered)
        self._warn(
            f"Policy name '{policy_name}' uses a reserved prefix "
            f"({', '.join(_RESERVED_PREFIXES)})."
        )

    def _validate_once(self, policy_name: str, definition: PolicyDefinition) -> None:
        key = policy_name.lower()
        if key in self._validated:
            return
        self._validated.add(key)
        if self._warn is None:
            return
        for warning in definition.retry.validate(policy_name):
            self._warn(warning)
        for warning in definition.circuit.validate(policy_name):
            self._warn(warning)
        for warning in definition.timeout.validate(policy_name):
            self._warn(warning)
        for warning in definition.rate_limiter.validate(policy_name):
            self._warn(warning)
        for warning in definition.bulkhead.validate(policy_name):
            self._warn(warning)
        for warning in definition.hedging.validate(policy_name):
            self._warn(warning)
