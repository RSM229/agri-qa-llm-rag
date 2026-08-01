#!/usr/bin/env python3
"""
应用程序启动脚本
提供简单的启动方式和环境检查
"""

import sys
import os
import subprocess

if sys.platform == 'win32':
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

def is_package_installed(package_name):
    """检查单个包是否已安装"""
    try:
        __import__(package_name.replace('-', '_'))
        return True
    except ImportError:
        return False

def parse_requirements(file_path):
    """解析requirements.txt文件，提取包名"""
    packages = []
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#'):
                    package = line.split('==')[0].split('>=')[0].split('<=')[0].split('<')[0].split('>')[0]
                    packages.append(package)
    except Exception as e:
        print(f"✗ 读取requirements.txt失败: {e}")
    return packages

def check_requirements():
    """检查必要的依赖包"""
    print("正在检查依赖包...")
    
    script_dir = os.path.dirname(os.path.abspath(__file__))
    requirements_path = os.path.join(script_dir, 'requirements.txt')
    
    if os.path.exists(requirements_path):
        print(f"✓ 找到requirements.txt")
        packages = parse_requirements(requirements_path)
        
        missing_packages = []
        installed_count = 0
        
        for package in packages:
            if is_package_installed(package):
                installed_count += 1
            else:
                missing_packages.append(package)
        
        print(f"\n已安装: {installed_count}/{len(packages)} 个包")
        
        if missing_packages:
            print(f"\n⚠ 缺失的依赖包 ({len(missing_packages)}个)，请手动安装:")
            for pkg in missing_packages:
                print(f"  - {pkg}")
            print(f"\n建议执行: pip install {' '.join(missing_packages)}")
            print("继续启动应用...")
        else:
            print("✓ 所有依赖包已安装")
    else:
        required_packages = [
            'flask',
            'flask-cors', 
            'flask-jwt-extended',
            'sqlalchemy',
            'requests',
            'werkzeug'
        ]
        
        missing_packages = []
        
        for package in required_packages:
            try:
                __import__(package.replace('-', '_'))
                print(f"✓ {package}")
            except ImportError:
                print(f"✗ {package} - 缺失")
                missing_packages.append(package)
        
        if missing_packages:
            print(f"\n⚠ 缺失的依赖包: {', '.join(missing_packages)}")
            print(f"建议执行: pip install {' '.join(missing_packages)}")
            print("继续启动应用...")
    
    print("✓ 依赖包检查完成")
    return True

def check_directories():
    """检查必要的目录"""
    print("\n正在检查目录结构...")
    
    script_dir = os.path.dirname(os.path.abspath(__file__))
    required_dirs = ['logs', 'uploads', 'instance']
    
    for dir_name in required_dirs:
        dir_path = os.path.join(script_dir, dir_name)
        if not os.path.exists(dir_path):
            os.makedirs(dir_path, exist_ok=True)
            print(f"✓ 创建目录: {dir_name}")
        else:
            print(f"✓ 目录存在: {dir_name}")

def start_application(production=False):
    """启动应用程序"""
    print("\n正在启动农产品病虫害智能问答系统...")
    print("=" * 50)
    
    try:
        script_dir = os.path.dirname(os.path.abspath(__file__))
        
        env = os.environ.copy()
        env['FLASK_ENV'] = 'production' if production else 'development'
        
        app_path = os.path.join(script_dir, 'app.py')
        cmd = [sys.executable, app_path]
        
        mode_color = "🔒" if production else "🔧"
        mode_label = "生产模式" if production else "开发模式"
        
        print(f"{mode_color} 模式: {mode_label}")
        print("🚀 启动服务器...")
        print("📡 服务地址: http://localhost:5000")
        print("🌐 Web界面: http://localhost:5000")
        print("📚 API文档: http://localhost:5000/api/v1")
        
        if production:
            print("⚠️  调试器已关闭")
        else:
            print("🔧 调试器已激活")
        
        print("=" * 50)
        print("按 Ctrl+C 停止服务器")
        print()
        
        subprocess.run(cmd, env=env, cwd=script_dir)
        
    except KeyboardInterrupt:
        print("\n\n👋 服务器已停止")
    except Exception as e:
        print(f"\n❌ 启动失败: {e}")
        sys.exit(1)

def show_help():
    """显示帮助信息"""
    print("""
农产品病虫害智能问答系统 - 启动脚本

用法:
    python start_app.py [选项]

选项:
    --check-only    仅检查环境，不启动应用
    --production    以生产模式启动（关闭调试器）
    --help, -h      显示此帮助信息

功能:
    ✓ 检查依赖包状态（不再自动安装）
    ✓ 创建必要的目录结构
    ✓ 启动开发/生产服务器
    ✓ 提供详细的状态信息

服务信息:
    - 主服务地址: http://localhost:5000
    - API文档: http://localhost:5000/api/v1
    - 问答API: http://localhost:5000/api/v1/qa
    - 语音识别API: http://localhost:5000/api/v1/speech
    - 图像识别API: http://localhost:5000/api/v1/recognition
    - 认证API: http://localhost:5000/api/v1/auth

测试账号:
    - 手机号: 13800138000
    - 密码: Test123456

示例:
    # 开发模式启动（默认，带调试器）
    python start_app.py
    
    # 生产模式启动（关闭调试器）
    python start_app.py --production
    
    # 仅检查环境
    python start_app.py --check-only
    """)

def main():
    """主函数"""
    args = sys.argv[1:]
    
    if '--help' in args or '-h' in args:
        show_help()
        return
    
    # 检查环境
    print("=" * 50)
    print("农产品病虫害智能问答系统 - 环境检查")
    print("=" * 50)
    
    if not check_requirements():
        print("\n❌ 环境检查失败，请手动安装依赖包")
        sys.exit(1)
    
    check_directories()
    
    if '--check-only' in args:
        print("\n✅ 环境检查完成")
        return
    
    # 判断启动模式
    production_mode = '--production' in args
    
    # 启动应用
    start_application(production=production_mode)

if __name__ == "__main__":
    main()