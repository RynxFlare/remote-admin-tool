import cv2
import numpy as np
import shutil
import sys
import tempfile
import os
import io
import time
import platform
import subprocess
import socket
import asyncio
import webbrowser
import aiohttp
import psutil
import ctypes
import threading
from vkbottle.bot import Bot, Message
from PIL import Image

VK_TOKEN = "ТВОЙ_ТОКЕН_ЗДЕСЬ"
GROUP_ID = 123456789       # ID твоего сообщества (без минуса)
ALLOWED_USER_ID = 123456789 # Твой личный VK ID          

SHELL_TIMEOUT = 60
MAX_OUTPUT = 3500
MAX_UPLOAD = 49 * 1024 * 1024  
CREATE_NO_WINDOW = 0x08000000

bot = Bot(token=VK_TOKEN)

def is_allowed(message: Message) -> bool:
    return message.from_id == ALLOWED_USER_ID

@bot.on.message(text="/start")
async def cmd_start(message: Message):
    if not is_allowed(message):
        await message.answer("⛔ Доступ запрещён.")
        return
    await message.answer(
        "🖥 Система:\n"
        "/sysinfo — состояние системы\n"
        "/lock — заблокировать экран\n"
        "/shutdown — выключить\n"
        "/reboot — перезагрузить\n\n"
        
        "👁 Слежка и медиа:\n"
        "/screenshot — скриншот\n"
        "/get <путь> — скачать файл с ПК\n"
        "/put <путь> — загрузить файл на ПК (ответом на документ)\n\n"

        "🌐 Сеть и загрузки:\n"
        "/wifi_passwords — пароли Wi-Fi\n"
        "/download <url> <path> — скачать файл на компьютер\n\n"
        
        "💻 Командная строка:\n"
        "/exec <команда> — выполнить команду\n"
        "/sh <команда> — выполнить в скрытом PowerShell\n"
        "/del <путь> — удалить файл или папку\n"
        "/kill <процесс> — убить процесс\n\n"
        
        "🖱 Управление ПК:\n"
        "/popup <текст> — вывести текст на центр экрана\n"
        "/set_clipboard <текст> — вставить текст в буфер\n"
        "/move_cursor <x> <y> — переместить курсор\n"
        "/click <left/right/middle> — клик мышью\n"
        "/open <путь> — запустить программу\n"
        "/browser <url> — открыть ссылку\n\n"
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
    await message.answer(text + f"Uptime: {uptime_str}")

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
        upload_server = await bot.api.photos.get_messages_upload_server(peer_id=message.peer_id)
        form = aiohttp.FormData()
        form.add_field("photo", img_bytes, filename="screenshot.png", content_type="image/png")
        async with aiohttp.ClientSession() as session:
            async with session.post(upload_server.upload_url, data=form) as resp:
                upload_result = await resp.json()
        if "photo" not in upload_result:
            await message.answer(f"❌ ВК не принял фото: {upload_result}")
            return
        saved = await bot.api.photos.save_messages_photo(
            photo=upload_result["photo"], server=upload_result["server"], hash=upload_result["hash"]
        )
        photo = saved[0] if isinstance(saved, list) else saved
        await bot.api.messages.send(peer_id=message.peer_id, random_id=0, attachment=f"photo{photo.owner_id}_{photo.id}")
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

@bot.on.message(text="/sh <cmd>")
async def cmd_sh(message: Message, cmd: str):
    if not is_allowed(message):
        return
    wrapped_cmd = f'powershell -WindowStyle Hidden -Command "{cmd}"'
    out = await _run_shell(wrapped_cmd)
    if len(out) > MAX_OUTPUT:
        out = out[:MAX_OUTPUT] + "\n…[обрезано]"
    await message.answer(f"💻 Выполнено:\n{out}" if out else "✅ Команда выполнена (пустой вывод).")

@bot.on.message(text="/get <path>")
async def cmd_get(message: Message, path: str):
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
        upload_server = await bot.api.docs.get_messages_upload_server(peer_id=message.peer_id, type="doc")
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
        saved = await bot.api.docs.save(file=upload_result["file"], title=file_name)
        doc = saved[0] if isinstance(saved, list) else saved.doc
        await bot.api.messages.send(peer_id=message.peer_id, random_id=0, attachment=f"doc{doc.owner_id}_{doc.id}")
    except Exception as e:
        await message.answer(f"❌ Ошибка при отправке: {e}")

@bot.on.message(text="/put <path>")
async def cmd_put(message: Message, path: str):
    if not is_allowed(message):
        return
    reply = message.reply_message
    if not reply or not reply.attachments:
        await message.answer("❌ Ответь командой /put <путь> на сообщение с файлом.")
        return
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

@bot.on.message(text="/popup <text>")
async def cmd_popup(message: Message, text: str):
    if not is_allowed(message):
        return
    threading.Thread(target=_show_popup, args=(text,), daemon=True).start()
    await message.answer("✅ Сообщение показано на экране.")

@bot.on.message(text="/set_clipboard <text>")
async def cmd_set_clipboard(message: Message, text: str):
    if not is_allowed(message):
        return
    try:
        proc = subprocess.run(["clip"], input=text.encode("utf-16le"), capture_output=True, timeout=5, creationflags=CREATE_NO_WINDOW)
        if proc.returncode != 0:
            await message.answer(f"❌ Ошибка clip.exe: {proc.stderr.decode('utf-8', 'replace')}")
            return
        await message.answer("✅ Текст скопирован в буфер обмена.")
    except Exception as e:
        await message.answer(f"❌ Ошибка: {e}")

@bot.on.message(text="/browser <url>")
async def cmd_browser(message: Message, url: str):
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
    if not is_allowed(message):
        return
    try:
        ctypes.windll.user32.SetCursorPos(x, y)
        await message.answer(f"✅ Курсор перемещён в ({x}, {y}).")
    except Exception as e:
        await message.answer(f"❌ Ошибка: {e}")

@bot.on.message(text="/click")
async def cmd_click(message: Message):
    if not is_allowed(message):
        return
    _mouse_click("left")
    await message.answer("✅ Левый клик.")

@bot.on.message(text="/click <button>")
async def cmd_click_button(message: Message, button: str):
    if not is_allowed(message):
        return
    button = button.lower()
    if button not in ("left", "right", "middle"):
        await message.answer("❌ Кнопка должна быть: left, right, middle.")
        return
    _mouse_click(button)
    await message.answer(f"✅ Клик: {button}.")

@bot.on.message(text="/open <path_or_program>")
async def cmd_open(message: Message, path_or_program: str):
    if not is_allowed(message):
        return

    target = path_or_program.strip()
    
    try:
        os.startfile(target)
        await message.answer(f"✅ Запускаю: {target}")
    except FileNotFoundError:
        await message.answer(f"❌ Файл или программа не найдены: {target}")
    except Exception as e:
        try:
            subprocess.Popen(target, shell=True, creationflags=CREATE_NO_WINDOW)
            await message.answer(f"✅ Выполняю: {target}")
        except Exception as e2:
            await message.answer(f"❌ Ошибка запуска: {e2}")

async def _run_shell(cmd: str) -> str:
    try:
        proc = await asyncio.create_subprocess_shell(
            cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            creationflags=CREATE_NO_WINDOW
        )
        try:
            stdout, _ = await asyncio.wait_for(proc.communicate(), SHELL_TIMEOUT)
        except asyncio.TimeoutError:
            proc.kill()
            return "[!] Время выполнения истекло"
        return stdout.decode("cp866", "replace").strip()
    except Exception as e:
        return f"[!] {e}"

def _lock_screen():
    sysname = platform.system()
    if sysname == "Windows":
        subprocess.Popen(["rundll32.exe", "user32.dll,LockWorkStation"], creationflags=CREATE_NO_WINDOW)
    elif sysname == "Darwin":
        subprocess.Popen(["/System/Library/CoreServices/Menu Extras/User.menu/Contents/Resources/CGSession", "-suspend"], creationflags=CREATE_NO_WINDOW)
    else:
        for cmd in (["loginctl", "lock-session"], ["xdg-screensaver", "lock"], ["gnome-screensaver-command", "-l"]):
            try:
                subprocess.Popen(cmd)
                return
            except FileNotFoundError:
                continue

def _system_shutdown(reboot: bool):
    sysname = platform.system()
    if sysname == "Windows":
        subprocess.Popen(["shutdown", "/r" if reboot else "/s", "/t", "0"], creationflags=CREATE_NO_WINDOW)
    elif sysname == "Darwin":
        verb = "restart" if reboot else "shut down"
        subprocess.Popen(["osascript", "-e", f'tell app "System Events" to {verb}'], creationflags=CREATE_NO_WINDOW)
    else:
        subprocess.Popen(["systemctl", "reboot" if reboot else "poweroff"], creationflags=CREATE_NO_WINDOW)

def _grab_screen() -> bytes:
    try:
        import mss
        with mss.mss() as sct:
            shot = sct.grab(sct.monitors[0])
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
        tk.Label(root, text=text, font=("Arial", 14), wraplength=380).pack(expand=True, padx=20, pady=20)
        tk.Button(root, text="OK", command=root.destroy, width=10).pack(pady=10)
        root.mainloop()
    except Exception as e:
        print(f"[popup] ошибка: {e}")

def _mouse_click(button: str = "left"):
    down_up = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010), "middle": (0x0020, 0x0040)}
    down, up = down_up[button]
    ctypes.windll.user32.mouse_event(down, 0, 0, 0, 0)
    ctypes.windll.user32.mouse_event(up, 0, 0, 0, 0)

@bot.on.message(text="/record <seconds>")
async def cmd_record(message: Message, seconds: int):
    if not is_allowed(message):
        return

    if seconds > 30:
        await message.answer("❌ Максимум 30 секунд, чтобы не забить память.")
        return

    await message.answer(f"🎥 Записываю экран {seconds} сек...")
    
    temp_video = tempfile.NamedTemporaryFile(suffix=".mp4", delete=False)
    temp_video.close()

    try:
        import mss
        with mss.mss() as sct:
            monitor = sct.monitors[1] 
            width = monitor["width"]
            height = monitor["height"]
            fps = 10
            
            fourcc = cv2.VideoWriter_fourcc(*'mp4v')
            out = cv2.VideoWriter(temp_video.name, fourcc, fps, (width, height))

            for _ in range(seconds * fps):
                frame = np.array(sct.grab(monitor))
                frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
                out.write(frame)
                await asyncio.sleep(1 / fps)

            out.release()

        await message.answer("📤 Отправляю видео в ВК...")
        
        upload_server = await bot.api.docs.get_messages_upload_server(
            peer_id=message.peer_id, type="doc"
        )
        
        file_name = "screen_record.mp4"
        with open(temp_video.name, "rb") as f:
            form = aiohttp.FormData()
            form.add_field("file", f, filename=file_name)
            async with aiohttp.ClientSession() as session:
                async with session.post(upload_server.upload_url, data=form) as resp:
                    upload_result = await resp.json()

        if "file" not in upload_result:
            await message.answer(f"❌ Ошибка загрузки: {upload_result}")
            return

        saved = await bot.api.docs.save(file=upload_result["file"], title=file_name)
        doc = saved[0] if isinstance(saved, list) else saved.doc

        await bot.api.messages.send(
            peer_id=message.peer_id,
            random_id=0,
            attachment=f"doc{doc.owner_id}_{doc.id}",
        )
        
    except Exception as e:
        await message.answer(f"❌ Ошибка записи: {e}")
    finally:
        if os.path.exists(temp_video.name):
            os.remove(temp_video.name)

@bot.on.message(text="/uninstall")
async def cmd_uninstall(message: Message):
    if not is_allowed(message):
        return

    await message.answer("💀 Удаляю бота и все следы...")

    current_exe = os.path.abspath(sys.argv[0])
    exe_name = os.path.basename(current_exe).replace(".exe", "")

    await _run_shell('schtasks /delete /tn "VK Bot" /f')

    startup_dir = os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup")
    if os.path.exists(startup_dir):
        for item in os.listdir(startup_dir):
            if item.endswith(".lnk") and exe_name.lower() in item.lower():
                try:
                    os.remove(os.path.join(startup_dir, item))
                except Exception:
                    pass

    meipass_dir = getattr(sys, '_MEIPASS', None)

    bat_path = os.path.join(tempfile.gettempdir(), "del_bot.bat")
    
    with open(bat_path, "w") as bat:
        bat.write("@echo off\n")
        bat.write("timeout /t 2 /nobreak >nul\n") 
        bat.write(f'del /f /q "{current_exe}"\n') 
        
        if meipass_dir:
            bat.write(f'rmdir /s /q "{meipass_dir}"\n')
            
        bat.write(f'del /f /q "{bat_path}"\n') 

    subprocess.Popen(bat_path, shell=True, creationflags=CREATE_NO_WINDOW)
    os._exit(0)

@bot.on.message(text="/del <path>")
async def cmd_del(message: Message, path: str):
    if not is_allowed(message):
        return
    full = os.path.expanduser(path.strip())
    if os.path.isdir(full):
        cmd = f'rmdir /s /q "{full}"'
    else:
        cmd = f'del /f /q "{full}"'
    
    await _run_shell(cmd)
    
    if not os.path.exists(full):
        await message.answer(f"🗑 Удалено: {path}")
    else:
        await message.answer(f"❌ Не удалось удалить: {path}")

@bot.on.message(text="/kill <process>")
async def cmd_kill(message: Message, process: str):
    if not is_allowed(message):
        return
    proc_name = process if process.endswith(".exe") else f"{process}.exe"
    
    out = await _run_shell(f'taskkill /f /im {proc_name}')
    
    if "SUCCESS" in out or "успешно" in out.lower() or not out:
        await message.answer(f"💀 Процесс {proc_name} убит.")
    else:
        await message.answer(f"❌ Ошибка:\n{out[:MAX_OUTPUT]}")

@bot.on.message(text="/download <url> <path>")
async def cmd_download(message: Message, url: str, path: str):
    if not is_allowed(message):
        return
    await message.answer(f"⬇️ Скачиваю файл...")
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url) as resp:
                if resp.status != 200:
                    await message.answer(f"❌ Ошибка HTTP: {resp.status}")
                    return
                full_path = os.path.expanduser(path.strip())
                with open(full_path, "wb") as f:
                    while True:
                        chunk = await resp.content.read(8192)
                        if not chunk:
                            break
                        f.write(chunk)
        await message.answer(f"✅ Файл сохранен: {full_path}")
    except Exception as e:
        await message.answer(f"❌ Ошибка: {e}")

if __name__ == "__main__":
    print("Бот запущен. Ожидаю команды…")
    bot.run()
