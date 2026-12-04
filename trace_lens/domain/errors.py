class DomainError(ValueError):
    pass


class Conflict(DomainError):
    pass


class ModelError(DomainError):
    pass


class TaskHalt(Exception):
    """内部：任务已在检查点主动停下，不再按异常重写状态。"""
