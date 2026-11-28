class GrokTalkError(Exception):
    """Base class for errors safe to show without command or conversation data."""


class ConfigError(GrokTalkError):
    pass


class CommandError(GrokTalkError):
    pass


class LinkError(GrokTalkError):
    pass
