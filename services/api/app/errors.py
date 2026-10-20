class AppError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, retryable: bool = False):
        self.code, self.message, self.status, self.retryable = code, message, status, retryable
        super().__init__(code)


def display_error(error):
    if error and error.get("code") == "MODEL_TIMING_INVALID":
        return {
            **error,
            "message": "识读结果的时间超出视频范围，本次生成未写入当前稿。可返回剧集页检查素材，或明确重试本集。",
        }
    return error
