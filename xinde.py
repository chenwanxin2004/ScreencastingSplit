import os
import qrcode
import socket
from http.server import BaseHTTPRequestHandler, HTTPServer
import subprocess
import sys
import json
import tkinter as tk
import threading
import requests
import time
import struct

# 配置
HTTP_PORT = 5001
MACAST_CLI_PATH = "/home/cwx/python/venv/bin/macast-cli"  # 假设 macast-cli 已安装到系统 PATH 中

class StatusWindow: 
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("投屏状态")
        # 直接指定靠右的位置，比如右边100像素
        self.root.geometry("350x120+1200+200")  # 1200为距离屏幕左边的像素，可根据你的屏幕宽度调整
        self.label = tk.Label(self.root, text="等待二维码扫描", font=("Arial", 16))
        self.label.pack(expand=True, fill="both", padx=20, pady=20)
        self.closed = False

    def update_status(self, text):
        if not self.closed:
            self.label.config(text=text)
            self.root.update()

    def close(self):
        if not self.closed:
            self.closed = True
            self.root.destroy()

    def run(self):
        self.root.mainloop()

def add_to_startup():
    """添加程序到开机自启动"""
    autostart_dir = os.path.expanduser("~/.config/autostart")
    os.makedirs(autostart_dir, exist_ok=True)
    desktop_file_path = os.path.join(autostart_dir, "video_streaming.desktop")
    with open(desktop_file_path, "w") as f:
        f.write(f"""[Desktop Entry]
Type=Application
Exec={sys.executable} {os.path.abspath(__file__)}
Hidden=false
NoDisplay=false
X-GNOME-Autostart-enabled=true
Name=VideoStreaming
Comment=Start video streaming service on boot
""")
    print("已添加到开机自启动")

def get_local_ip():
    """获取本地 IP 地址"""
    hostname = socket.gethostname()
    ip = socket.gethostbyname(hostname)
    # 如果获取到的是回环地址（127.0.1.1），尝试通过 socket 获取实际的局域网 IP
    if ip.startswith("127."):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))  # 使用 Google 的公共 DNS 服务器
            ip = s.getsockname()[0]
    return ip

def generate_qr_code(ip, port, status_window):
    """生成二维码并用 feh 打开，窗口标题为‘请扫描二维码’"""
    qr_data = f"http://{ip}:{port}"
    qr = qrcode.QRCode(version=1, box_size=10, border=5)
    qr.add_data(qr_data)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    img_path = "/tmp/qr_code.png"
    img.save(img_path)
    print(f"请用微信扫描二维码连接到 {qr_data}")

    # 更新状态窗口
    status_window.update_status("二维码已生成，请扫描")

    # 用 feh 居中弹出二维码窗口
    subprocess.Popen([
        'feh',
        '--title', '请扫描二维码',
        '--geometry', '400x400+760+200',  # Y坐标从340改为200，窗口更靠上
        '--scale-down',
        '--borderless',
        '--auto-zoom',
        img_path
    ])
    print("已用 feh 打开二维码")

def setup_mpv_config():
    """创建 MPV 配置文件"""
    mpv_config_dir = os.path.expanduser("~/.config/mpv")
    os.makedirs(mpv_config_dir, exist_ok=True)
    config_path = os.path.join(mpv_config_dir, "mpv.conf")
    
    # 只在配置文件不存在时创建
    if not os.path.exists(config_path):
        with open(config_path, "w") as f:
            f.write("""fullscreen=yes
keepaspect=yes
video-align=center
# 竖屏视频自动上下加黑边，横屏不变
""")
        print("已创建 MPV 配置文件")

def start_macast():
    """启动 Macast 服务并设置 MPV"""
    try:
        # 检查 Macast 是否已经在运行
        result = subprocess.run(['pgrep', '-f', 'macast-cli'], capture_output=True, text=True)
        if not result.stdout:
            # 设置 MPV 配置
            setup_mpv_config()
            
            # 启动 Macast
            print("正在启动 Macast 服务...")
            process = subprocess.Popen([MACAST_CLI_PATH], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            time.sleep(2)  # 等待服务启动
            
            if process.poll() is None:
                print("Macast 服务已启动")
                return True
            else:
                print("Macast 服务启动失败")
                return False
        return True
    except Exception as e:
        print(f"启动 Macast 时出错: {e}")
        return False

def cleanup_macast_processes():
    """清理所有运行中的 Macast 进程"""
    result = subprocess.run(['pgrep', '-f', 'macast-cli'], capture_output=True, text=True)
    if result.stdout:
        pids = result.stdout.strip().split('\n')
        for pid in pids:
            subprocess.run(['kill', '-9', pid])
            print(f"已强制终止 Macast 进程 (PID: {pid})")

def check_dlna_device():
    """检查 DLNA 设备"""
    SSDP_ADDR = "239.255.255.250"
    SSDP_PORT = 1900
    
    try:
        # 创建多播套接字
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        
        # 绑定到指定端口
        sock.bind(('', SSDP_PORT))
        
        # 加入多播组
        mreq = struct.pack('4sl', socket.inet_aton(SSDP_ADDR), socket.INADDR_ANY)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
        
        # 设置超时
        sock.settimeout(3)
        
        # 发送 M-SEARCH 请求
        search_request = '\r\n'.join([
            'M-SEARCH * HTTP/1.1',
            f'HOST: {SSDP_ADDR}:{SSDP_PORT}',
            'MAN: "ssdp:discover"',
            'ST: urn:schemas-upnp-org:device:MediaRenderer:1',
            'MX: 3',
            '',
            ''
        ])
        
        sock.sendto(search_request.encode(), (SSDP_ADDR, SSDP_PORT))
        
        # 尝试接收响应
        start_time = time.time()
        while time.time() - start_time < 3:
            try:
                data, addr = sock.recvfrom(1024)
                print(f"收到来自 {addr} 的 DLNA 响应")
                if b'MediaRenderer' in data:
                    return True
            except socket.timeout:
                continue
            
    except Exception as e:
        print(f"DLNA 设备检测出错: {e}")
    finally:
        try:
            sock.close()
        except:
            pass
    return False

class WebPageHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        global status_window, qr_scanned  # 增加全局变量 qr_scanned
        if self.path == "/":
            # 关闭二维码窗口和图片
            img_path = "/tmp/qr_code.png"
            subprocess.run(['pkill', '-f', 'feh'])
            if os.path.exists(img_path):
                os.remove(img_path)

            # 更新状态窗口为"等待投屏"
            if status_window:
                status_window.update_status("等待投屏")
                qr_scanned = True  # 标记二维码已扫描
            
            self.send_response(200)
            self.send_header("Content-type", "text/html")
            self.end_headers()
            html_content = """
            <html>
            <head>
                <title>投屏服务</title>
                <meta charset="utf-8">
                <meta name="viewport" content="width=device-width, initial-scale=1">
                <style>
                    body {
                        margin: 20px;
                        font-family: Arial;
                        text-align: center;
                    }
                    .instructions {
                        margin: 20px;
                        padding: 20px;
                        background: #f5f5f5;
                        border-radius: 10px;
                    }
                    h1 {
                        color: #333;
                    }
                </style>
            </head>
            <body>
                <h1>cwx-virtual-machine</h1>
                <div class="instructions">
                    <p>请按照以下步骤操作：</p>
                    <p>1. 在手机上打开需要投屏的视频</p>
                    <p>2. 点击视频播放器中的投屏图标</p>
                    <p>3. 选择本设备进行投屏</p>
                </div>
                <script>
                    // 添加轮询检查是否有投屏请求
                    function checkCasting() {
                        fetch('/check_casting')
                            .then(response => response.json())
                            .then(data => {
                                if (data.casting) {
                                    // 有投屏请求时，启动 Macast
                                    fetch('/start_macast');
                                }
                            });
                    }
                    // 每5秒检查一次
                    setInterval(checkCasting, 5000);
                </script>
            </body>
            </html>
            """
            self.wfile.write(html_content.encode())
        elif self.path == "/check_casting":
            has_casting = check_dlna_device()
            # 只在二维码已扫描且发现设备时才启动 Macast
            if has_casting and qr_scanned and not hasattr(self.server, 'macast_started'):
                if status_window:
                    # 设备发现时更新状态窗口，居中放大显示
                    screen_width = status_window.root.winfo_screenwidth()
                    screen_height = status_window.root.winfo_screenheight()
                    window_width = 600
                    window_height = 200
                    x = (screen_width - window_width) // 2
                    y = (screen_height - window_height) // 2
                    # 更新窗口大小和位置
                    status_window.root.geometry(f"{window_width}x{window_height}+{x}+{y}")
                    status_window.label.config(font=("Arial", 32, "bold"))
                    status_window.update_status("已发现设备!")
                    time.sleep(1)  # 显示1秒
                self.server.macast_started = start_macast()
                if self.server.macast_started:
                    if status_window:
                        # 保持窗口居中，更新状态
                        status_window.update_status("准备播放...")
                        time.sleep(2)  # 显示2秒
                        # 关闭状态窗口
                        status_window.close()
                else:
                    if status_window:
                        # 连接失败时的提示也保持居中放大
                        status_window.update_status("连接失败，请重试")
                        time.sleep(2)  # 显示2秒
            self.send_response(200)
            self.send_header("Content-type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"casting": has_casting}).encode())
   
def start_http_server():
    """启动 HTTP 服务器"""
    server_address = ('0.0.0.0', HTTP_PORT)  # 绑定到所有网络接口
    httpd = HTTPServer(server_address, WebPageHandler)
    print(f"HTTP 服务器已启动，访问地址：http://{get_local_ip()}:{HTTP_PORT}")
    httpd.serve_forever()

if __name__ == "__main__":
    
    global status_window, qr_scanned  # 定义全局变量
    qr_scanned = False  # 初始化为 False，表示二维码未扫描
    status_window = None
    try:
        # 清理遗留进程
        cleanup_macast_processes()
        add_to_startup()
        # 等待用户会话服务就绪
        while not os.path.exists(f"/run/user/{os.getuid()}/bus"):
            print("等待用户会话服务就绪...")
            time.sleep(1)
        # 创建状态窗口
        status_window = StatusWindow()
        # 生成二维码
        generate_qr_code(get_local_ip(), HTTP_PORT, status_window)
        # 启动 HTTP 服务器线程
        server_thread = threading.Thread(target=start_http_server, daemon=True)
        server_thread.start()
        # 主线程运行 tkinter
        status_window.run()
    except Exception as e:
        print(f"程序运行出错: {e}")
        with open(os.path.expanduser("~/python/logs/startup_debug.log"), "a") as f:
            f.write(f"程序运行出错: {str(e)}\n")
