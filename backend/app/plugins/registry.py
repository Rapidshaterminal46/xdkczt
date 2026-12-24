from __future__ import annotations

from app.plugins.contracts import FactorContext, FactorOutput, FactorPlugin, StrategyPlugin


class PluginRegistryError(ValueError):
    pass


class FactorRegistry:
    def __init__(self) -> None:
        self._plugins: dict[str, FactorPlugin] = {}

    def register(self, plugin: FactorPlugin) -> None:
        if plugin.key in self._plugins:
            raise PluginRegistryError(f"DUPLICATE_FACTOR:{plugin.key}")
        self._plugins[plugin.key] = plugin

    def keys(self) -> tuple[str, ...]:
        return tuple(sorted(self._plugins))

    def evaluate(self, key: str, context: FactorContext) -> FactorOutput:
        plugin = self._plugins.get(key)
        if plugin is None:
            raise PluginRegistryError(f"FACTOR_NOT_FOUND:{key}")
        missing = plugin.required_intervals.difference(context.klines)
        if missing:
            raise PluginRegistryError(f"MISSING_INTERVALS:{','.join(sorted(missing))}")
        output = plugin.evaluate(context)
        if output.key != plugin.key or output.version != plugin.version:
            raise PluginRegistryError(f"INVALID_FACTOR_OUTPUT:{plugin.key}")
        return output


class StrategyRegistry:
    def __init__(self) -> None:
        self._plugins: dict[str, StrategyPlugin] = {}

    def register(self, plugin: StrategyPlugin) -> None:
        if plugin.key in self._plugins:
            raise PluginRegistryError(f"DUPLICATE_STRATEGY:{plugin.key}")
        self._plugins[plugin.key] = plugin

    def keys(self) -> tuple[str, ...]:
        return tuple(sorted(self._plugins))

    def get(self, key: str) -> StrategyPlugin:
        plugin = self._plugins.get(key)
        if plugin is None:
            raise PluginRegistryError(f"STRATEGY_NOT_FOUND:{key}")
        return plugin
