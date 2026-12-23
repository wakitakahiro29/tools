"""text を clipboard に入れる。長いときは split して、全部を clipboard history（Win+V）に入れる"""
import subprocess, time

LIMIT = 10000  # 1回に paste する文字数


def copy(s):
    subprocess.run("clip", input=s.encode("utf-16"), check=True)


def send(text):
    parts = [text[i:i + LIMIT] for i in range(0, len(text), LIMIT)]
    n = len(parts)
    for k in range(n, 0, -1):  # 後ろから copy して、1 を一番上にする
        part = parts[k - 1]
        if k < n:
            part = f"資料 {k}/{n} です。まだ続くので「OK」とだけ答えて。\n\n{part}"
        elif n > 1:
            part = f"資料 {k}/{n} です。これで全部です。\n\n{part}"
        copy(part)
        print(f"{k}/{n} copied")
        if k > 1:
            time.sleep(1)      # 速すぎると history に残らないことがある


def paste():
    """clipboard の text を読む"""
    import tkinter
    root = tkinter.Tk()
    root.withdraw()
    try:
        return root.clipboard_get()
    except tkinter.TclError:       # 空か、text ではない
        return ""
    finally:
        root.destroy()
