import os
import io
import time
import platform
import subprocess
import socket
import asyncio
import subprocess
import webbrowser
import aiohttp
import psutil
import ctypes
import tempfile
from vkbottle import DocMessagesUploader
from vkbottle.bot import Bot, Message
from PIL import Image


VK_TOKEN = ""       # <<< Токен из настроек сообщества
GROUP_ID =                      
ALLOWED_USER_ID =               
# ──────────────────────────────────────────────────────

SHELL_TIMEOUT = 60
MAX_OUTPUT = 3500
MAX_UPLOAD = 49 * 1024 * 1024  

bot = Bot(token=VK_TOKEN)


def is_allowed(message: Message) -> bool:
    return message.from_id == ALLOWED_USER_ID


@bot.on.message(text="/start")
async def cmd_start(message: Message):
    if not is_allowed(message):
        await message.answer("⛔ Доступ запрещён.")
        return
    await message.answer(
        "/sysinfo — состояние системы\n"
        "/screenshot — скриншот\n"
        "/exec <команда> — выполнить команду\n"
        "/get <путь> — скачать файл с ПК\n"
        "/put <путь> — загрузить файл на ПК (ответом на документ)\n"
        "/lock — заблокировать экран\n"
        "/shutdown — выключить\n"
        "/reboot — перезагрузить\n"
        "/popup - вывести текст на центр экрана\n"
        "/set_clipboard - вставить текст в буфер обмена\n"
        "/browser <url> - открыть ссылку в браузере\n"
        "/move_cursor <x> <y> — переместить курсор\n"
        "/click - клик мышью\n"
        "/open <программа> — запустить программу\n"
        

    )


@bot.on.message(text="/sysinfo")
async def cmd_sysinfo(message: Message):
    if not is_allowed(message):
        return

    vm = psutil.virtual_memory()
    try:
        uptime = time.time() - psutil.boot_time()
        uptime_str = f"{int(uptime // 3600)} ч {int((uptime % 3600) // 60)} мин"
    except Exception:
        uptime_str = "?"

    hostname = socket.gethostname()
    try:
        local_ip = socket.gethostbyname(hostname)
    except Exception:
        local_ip = "?"

    text = (
        f"🖥 {hostname} ({local_ip})\n"
        f"OS: {platform.system()} {platform.release()}\n"
        f"CPU: {psutil.cpu_percent(interval=0.5)}% ({psutil.cpu_count()} ядер)\n"
        f"RAM: {vm.used // 2**20} / {vm.total // 2**20} МБ ({vm.percent}%)\n"
    )
    try:
        disk = psutil.disk_usage("/" if os.name != "nt" else "C:\\")
        text += f"Диск: {disk.used // 2**30} / {disk.total // 2**30} ГБ ({disk.percent}%)\n"
    except Exception:
        pass
    text += f"Uptime: {uptime_str}"
    await message.answer(text)


@bot.on.message(text="/screenshot")
async def cmd_screenshot(message: Message):
    if not is_allowed(message):
        return

    await message.answer("📸 Делаю скриншот…")

    try:
        img_bytes = _grab_screen()

        if len(img_bytes) > 50 * 1024 * 1024:
            await message.answer("❌ Скриншот слишком большой.")
            return

        upload_server = await bot.api.photos.get_messages_upload_server(
            peer_id=message.peer_id
        )

        form = aiohttp.FormData()
        form.add_field(
            "photo",
            img_bytes,
            filename="screenshot.png",
            content_type="image/png",
        )

        async with aiohttp.ClientSession() as session:
            async with session.post(upload_server.upload_url, data=form) as resp:
                upload_result = await resp.json()

        # Если ВК вернул ошибку вместо photo — показываем её
        if "photo" not in upload_result:
            await message.answer(f"❌ ВК не принял фото: {upload_result}")
            return

        saved = await bot.api.photos.save_messages_photo(
            photo=upload_result["photo"],
            server=upload_result["server"],
            hash=upload_result["hash"],
        )

        photo = saved[0] if isinstance(saved, list) else saved
        await bot.api.messages.send(
            peer_id=message.peer_id,
            random_id=0,
            attachment=f"photo{photo.owner_id}_{photo.id}",
        )
    except Exception as e:
        await message.answer(f"❌ Ошибка при отправке скриншота: {e}")

@bot.on.message(text="/exec <cmd>")
async def cmd_exec(message: Message, cmd: str):
    if not is_allowed(message):
        return
    out = await _run_shell(cmd)
    if len(out) > MAX_OUTPUT:
        out = out[:MAX_OUTPUT] + "\n…[обрезано]"
    await message.answer(out or "(пустой вывод)")


@bot.on.message(text="/get <path>")
async def cmd_get(message: Message, path: str):
    """Скачать файл с ПК и отправить в VK."""
    if not is_allowed(message):
        return

    full_path = os.path.expanduser(path.strip())
    if not os.path.isfile(full_path):
        await message.answer("❌ Файл не найден.")
        return
    if os.path.getsize(full_path) > MAX_UPLOAD:
        await message.answer("❌ Файл больше 49 МБ (лимит ВК).")
        return

    await message.answer("📤 Загружаю файл в VK…")

    try:
        upload_server = await bot.api.docs.get_messages_upload_server(
            peer_id=message.peer_id, type="doc"
        )

        file_name = os.path.basename(full_path)
        with open(full_path, "rb") as f:
            form = aiohttp.FormData()
            form.add_field("file", f, filename=file_name)
            async with aiohttp.ClientSession() as session:
                async with session.post(upload_server.upload_url, data=form) as resp:
                    upload_result = await resp.json()

        if "file" not in upload_result:
            await message.answer(f"❌ Ошибка загрузки: {upload_result}")
            return

        saved = await bot.api.docs.save(
            file=upload_result["file"], title=file_name
        )
        doc = saved[0] if isinstance(saved, list) else saved.doc

        await bot.api.messages.send(
            peer_id=message.peer_id,
            random_id=0,
            attachment=f"doc{doc.owner_id}_{doc.id}",
        )
    except Exception as e:
        await message.answer(f"❌ Ошибка при отправке: {e}")


@bot.on.message(text="/put <path>")
async def cmd_put(message: Message, path: str):
    """Загрузить файл на ПК (ответом на сообщение с документом)."""
    if not is_allowed(message):
        return

    reply = message.reply_message
    if not reply or not reply.attachments:
        await message.answer("❌ Ответь командой /put <путь> на сообщение с файлом.")
        return

    # Ищем документ среди вложений
    doc_attachment = None
    for att in reply.attachments:
        if att.type == "doc":
            doc_attachment = att.doc
            break

    if not doc_attachment:
        await message.answer("❌ В сообщении нет документа.")
        return

    dest = os.path.expanduser(path.strip())
    if os.path.isdir(dest):
        dest = os.path.join(dest, doc_attachment.title or "uploaded_file")

    await message.answer(f"📥 Скачиваю файл на ПК: {dest}")

    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(doc_attachment.url) as resp:
                if resp.status != 200:
                    await message.answer(f"❌ Ошибка скачивания: HTTP {resp.status}")
                    return
                with open(dest, "wb") as f:
                    while True:
                        chunk = await resp.content.read(8192)
                        if not chunk:
                            break
                        f.write(chunk)
        await message.answer(f"✅ Файл сохранён: {dest}")
    except Exception as e:
        await message.answer(f"❌ Ошибка при сохранении: {e}")


@bot.on.message(text="/lock")
async def cmd_lock(message: Message):
    if not is_allowed(message):
        return
    try:
        _lock_screen()
        await message.answer("🔒 Экран заблокирован.")
    except Exception as e:
        await message.answer(f"❌ Ошибка: {e}")


@bot.on.message(text="/shutdown")
async def cmd_shutdown(message: Message):
    if not is_allowed(message):
        return
    await message.answer("🔌 Выключаюсь…")
    _system_shutdown(reboot=False)


@bot.on.message(text="/reboot")
async def cmd_reboot(message: Message):
    if not is_allowed(message):
        return
    await message.answer("🔄 Перезагружаюсь…")
    _system_shutdown(reboot=True)


# ─── ХЕЛПЕРЫ ───
async def _run_shell(cmd: str) -> str:
    try:
        proc = await asyncio.create_subprocess_shell(
            cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            stdout, _ = await asyncio.wait_for(proc.communicate(), SHELL_TIMEOUT)
        except asyncio.TimeoutError:
            proc.kill()
            return "[!] Время выполнения истекло"
        return stdout.decode("utf-8", "replace").strip()
    except Exception as e:
        return f"[!] {e}"


def _lock_screen():
    sysname = platform.system()
    if sysname == "Windows":
        subprocess.Popen(["rundll32.exe", "user32.dll,LockWorkStation"])
    elif sysname == "Darwin":
        subprocess.Popen([
            "/System/Library/CoreServices/Menu Extras/User.menu/"
            "Contents/Resources/CGSession", "-suspend"
        ])
    else:
        for cmd in (["loginctl", "lock-session"],
                    ["xdg-screensaver", "lock"],
                    ["gnome-screensaver-command", "-l"]):
            try:
                subprocess.Popen(cmd)
                return
            except FileNotFoundError:
                continue
        raise RuntimeError("не найден способ блокировки")


def _system_shutdown(reboot: bool):
    sysname = platform.system()
    if sysname == "Windows":
        subprocess.Popen(["shutdown", "/r" if reboot else "/s", "/t", "0"])
    elif sysname == "Darwin":
        verb = "restart" if reboot else "shut down"
        subprocess.Popen(["osascript", "-e", f'tell app "System Events" to {verb}'])
    else:
        subprocess.Popen(["systemctl", "reboot" if reboot else "poweroff"])

def _grab_screen() -> bytes:
    """Делает скриншот экрана и возвращает PNG в виде байтов."""
    try:
        import mss
        with mss.mss() as sct:
            shot = sct.grab(sct.monitors[0])
            from PIL import Image
            img = Image.frombytes("RGB", shot.size, shot.rgb)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            return buf.getvalue()
    except Exception:
        from PIL import ImageGrab
        img = ImageGrab.grab()
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    def _show_popup(text: str):
        """Показывает окно по центру экрана (Windows/Linux/macOS)."""
    try:
        import tkinter as tk

        root = tk.Tk()
        root.title("Сообщение")
        root.attributes("-topmost", True)  

        screen_w = root.winfo_screenwidth()
        screen_h = root.winfo_screenheight()

        win_w, win_h = 400, 150
        x = (screen_w - win_w) // 2
        y = (screen_h - win_h) // 2

        root.geometry(f"{win_w}x{win_h}+{x}+{y}")
        root.resizable(False, False)

        label = tk.Label(root, text=text, font=("Arial", 14), wraplength=380)
        label.pack(expand=True, padx=20, pady=20)

        btn = tk.Button(root, text="OK", command=root.destroy, width=10)
        btn.pack(pady=10)


        root.mainloop()
    except Exception as e:
        print(f"[popup] ошибка: {e}")
    
    @bot.on.message(text="/popup <text>")
    async def cmd_popup(message: Message, text: str):
        """Показать сообщение по центру экрана (Windows)."""
        if not is_allowed(message):
            return
        import threading
        threading.Thread(target=_show_popup, args=(text,), daemon=True).start()
        await message.answer("✅ Сообщение показано на экране.")

@bot.on.message(text="/set_clipboard <text>")
async def cmd_set_clipboard(message: Message, text: str):
    """Записать текст в буфер обмена Windows."""
    if not is_allowed(message):
        return

    try:
        proc = subprocess.run(
            ["clip"],
            input=text.encode("utf-16le"),  # важно: clip ждёт UTF-16LE
            capture_output=True,
            timeout=5,
        )
        if proc.returncode != 0:
            err = proc.stderr.decode("utf-8", "replace")
            await message.answer(f"❌ Ошибка clip.exe: {err}")
            return
        await message.answer("✅ Текст скопирован в буфер обмена.")
    except FileNotFoundError:
        await message.answer("❌ clip.exe не найден (не Windows?).")
    except Exception as e:
        await message.answer(f"❌ Ошибка: {e}")


@bot.on.message(text="/browser <url>")
async def cmd_browser(message: Message, url: str):
    """Открыть URL в браузере по умолчанию."""
    if not is_allowed(message):
        return

    if not (url.startswith("http://") or url.startswith("https://")):
        url = "https://" + url

    try:
        webbrowser.open(url)
        await message.answer(f"✅ Открываю: {url}")
    except Exception as e:
        await message.answer(f"❌ Ошибка: {e}")

@bot.on.message(text="/move_cursor <x:int> <y:int>")
async def cmd_move_cursor(message: Message, x: int, y: int):
    """Переместить курсор в координаты (x, y)."""
    if not is_allowed(message):
        return

    try:
        ctypes.windll.user32.SetCursorPos(x, y)
        await message.answer(f"✅ Курсор перемещён в ({x}, {y}).")
    except Exception as e:
        await message.answer(f"❌ Ошибка: {e}")

@bot.on.message(text="/click")
async def cmd_click(message: Message):
    """Левый клик в текущей позиции курсора."""
    if not is_allowed(message):
        return
    _mouse_click("left")
    await message.answer("✅ Левый клик.")


@bot.on.message(text="/click <button>")
async def cmd_click_button(message: Message, button: str):
    """Клик указанной кнопкой: left, right, middle."""
    if not is_allowed(message):
        return
    button = button.lower()
    if button not in ("left", "right", "middle"):
        await message.answer("❌ Кнопка должна быть: left, right, middle.")
        return
    _mouse_click(button)
    await message.answer(f"✅ Клик: {button}.")


def _mouse_click(button: str = "left"):
    """Клик мышью через WinAPI."""
    down_up = {
        "left":   (0x0002, 0x0004),  
        "right":  (0x0008, 0x0010),  
        "middle": (0x0020, 0x0040),  
    }
    down, up = down_up[button]
    ctypes.windll.user32.mouse_event(down, 0, 0, 0, 0)
    ctypes.windll.user32.mouse_event(up, 0, 0, 0, 0)

@bot.on.message(text="/open <program>")
async def cmd_start(message: Message, program: str):
    """Запустить программу на ПК."""
    if not is_allowed(message):
        return

    SAFE_APPS = {
        "notepad":   "notepad.exe",
        "calc":      "calc.exe",
        "mspaint":   "mspaint.exe",
        "explorer":  "explorer.exe",
        "cmd":       "cmd.exe",
        "powershell":"powershell.exe",
        "taskmgr":   "taskmgr.exe",
        "control":   "control.exe",
        "chrome":    "chrome.exe",
        "firefox":   "firefox.exe",
        "edge":      "msedge.exe",
        "net user":  "net.exe",
        "diskpart":  "diskpart.exe"


    }

    program = program.lower().strip()
    exe = SAFE_APPS.get(program)
    if exe is None:
        await message.answer(
            f"❌ Программа «{program}» не в белом списке.\n"
            f"Доступно: {', '.join(sorted(SAFE_APPS))}"
        )
        return

    try:
        subprocess.Popen([exe], shell=False)
        await message.answer(f"✅ Запущено: {program}")
    except FileNotFoundError:
        await message.answer(f"❌ Не найден исполняемый файл: {exe}")
    except Exception as e:
        await message.answer(f"❌ Ошибка: {e}")

    
if __name__ == "__main__":
    print("Бот запущен. Ожидаю команды…")
    bot.run() 