import os

def get_file():
    return f"{__file__} in: {os.getcwd()}"


def get_file_content(path):
    with open(path, "r") as f:
        return f.read()