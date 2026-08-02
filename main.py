import os
import datetime
import time
import torch

def fib(n):
    a, b= 0, 1
    for i in range(n):
        a ,b = b, a+b
        yield a


ROOT = "/kaggle/working"
with open(f"{ROOT}/results.txt", "w") as f:
    f.write(f"cuda : {torch.cuda.is_available()} \n")
    f.write(f"start at: {datetime.datetime.now()} \n")
    for num in fib(100):
        f.write(f"{num} | \n")
        time.sleep(0.2)
    f.write(f"End at: {datetime.datetime.now()}")


with open(f"{ROOT}/temp.txt", "w") as f:
    f.write("another file ...")