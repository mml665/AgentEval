"""An explicitly selected file takes precedence over inherited pilot settings."""
import os


def apply_values(values):
    credentials = ("DASHSCOPE_API_KEY", "OPENAI_API_KEY")
    if any(key in values for key in credentials):
        for key in credentials:
            os.environ.pop(key, None)
    for key, value in values.items():
        if key.startswith(("DASHSCOPE_", "OPENAI_", "RAG_")):
            if value:
                os.environ[key] = value
            else:
                os.environ.pop(key, None)


def configure_from_file(path):
    from dotenv import dotenv_values
    apply_values(dotenv_values(path))
