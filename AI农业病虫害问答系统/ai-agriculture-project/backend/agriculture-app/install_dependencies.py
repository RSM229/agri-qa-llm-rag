#!/usr/bin/env python3
"""
依赖安装脚本
解决Windows环境下的依赖安装问题
"""

import subprocess
import sys
import os

def run_command(command, description):
    """运行命令并处理错误"""
    print(f"\n{'='*60}")
    print(f"正在执行: {description}")
    print(f"命令: {command}")
    print('='*60)
    
    try:
        result = subprocess.run(command, shell=True, check=True, capture_output=True, text=True)
        print(f"✅ {description} 成功完成")
        if result.stdout:
            print("输出:", result.stdout[:500])  # 只显示前500个字符
        return True
    except subprocess.CalledProcessError as e:
        print(f"❌ {description} 失败")
        print(f"错误码: {e.returncode}")
        print(f"错误信息: {e.stderr}")
        return False

def check_python_version():
    """检查Python版本"""
    print("Python版本检查:")
    print(f"Python版本: {sys.version}")
    if sys.version_info < (3, 8):
        print("⚠️  警告: 建议使用Python 3.8或更高版本")
    else:
        print("✅ Python版本符合要求")

def upgrade_pip():
    """升级pip"""
    return run_command("python -m pip install --upgrade pip", "升级pip")

def install_core_dependencies():
    """安装核心依赖"""
    
    # 基础Web框架依赖
    core_deps = [
        "Flask>=2.3.0",
        "Flask-CORS>=4.0.0", 
        "Flask-JWT-Extended>=4.5.0",
        "Flask-SQLAlchemy>=3.0.0",
        "Flask-Migrate>=4.0.0",
        "PyMySQL>=1.1.0",
        "redis>=4.6.0",
        "marshmallow>=3.20.0",
        "flask-marshmallow>=0.15.0",
        "marshmallow-sqlalchemy>=0.29.0",
    ]
    
    # 工具库
    utils_deps = [
        "requests>=2.31.0",
        "urllib3>=2.1.0", 
        "python-dotenv>=1.0.0",
        "click>=8.1.0",
        "Werkzeug>=2.3.0",
        "Jinja2>=3.1.0",
        "itsdangerous>=2.1.0",
        "colorlog>=6.7.0",
        "python-decouple>=3.8",
        "cachetools>=5.3.0",
        "pydantic>=2.8.0",
    ]
    
    # 图片处理 - 使用兼容的版本
    image_deps = [
        "Pillow>=9.0.0,<11.0.0",
        "opencv-python>=4.8.0"
    ]
    
    # 数据分析
    data_deps = [
        "numpy>=1.24.0",
        "pandas>=2.0.0"
    ]
    
    all_deps = core_deps + utils_deps + image_deps + data_deps
    
    for dep in all_deps:
        if not run_command(f"pip install \"{dep}\"", f"安装 {dep}"):
            print(f"⚠️  {dep} 安装失败，继续安装其他依赖...")

def install_ml_dependencies():
    """安装机器学习依赖"""
    print("\n正在安装机器学习依赖...")
    
    # PyTorch (CPU版本，适用于Windows)
    torch_deps = [
        "torch>=2.0.0,<2.2.0",
        "torchvision>=0.15.0,<0.17.0",
        "torchaudio>=2.0.0,<2.2.0"
    ]
    
    for dep in torch_deps:
        if not run_command(f"pip install \"{dep}\"", f"安装 {dep}"):
            print(f"⚠️  {dep} 安装失败，尝试从其他源安装...")
            run_command(f"pip install \"{dep}\" -i https://pypi.org/simple/", f"备用安装 {dep}")
    
    # Transformers和相关库
    transformer_deps = [
        "transformers>=4.35.0",
        "accelerate>=0.24.0",
        "sentencepiece>=0.1.99",
        "protobuf>=3.20.0"
    ]
    
    for dep in transformer_deps:
        run_command(f"pip install \"{dep}\"", f"安装 {dep}")
    
    # 可选的优化库
    optional_deps = [
        "bitsandbytes>=0.41.0",
        "auto-gptq>=0.7.0", 
        "optimum>=1.16.0"
    ]
    
    for dep in optional_deps:
        run_command(f"pip install \"{dep}\"", f"安装可选依赖 {dep}")

def install_optional_dependencies():
    """安装可选依赖"""
    print("\n正在安装可选依赖...")
    print("注意: 以下依赖为可选，安装失败不影响基本功能")
    
    optional_list = [
        # ERNIE-VL相关 (PaddlePaddle)
        # "paddlepaddle>=2.5.0",
        # "paddlenlp>=2.6.0", 
        # "paddleocr>=2.7.0",
        
        # 开发工具
        "pytest>=7.4.0",
        "black>=23.7.0", 
        "flake8>=6.1.0",
        "isort>=5.12.0"
    ]
    
    for dep in optional_list:
        run_command(f"pip install \"{dep}\"", f"安装可选依赖 {dep}")

def create_requirements_simplified():
    """创建简化版本的requirements文件"""
    simplified_requirements = """# 农产品病虫害智能问答系统 - 简化依赖包

# Web框架
Flask>=2.3.0
Flask-CORS>=4.0.0
Flask-JWT-Extended>=4.5.0
Flask-SQLAlchemy>=3.0.0
Flask-Migrate>=4.0.0

# 数据库
PyMySQL>=1.1.0
redis>=4.6.0

# 数据验证
marshmallow>=3.20.0
flask-marshmallow>=0.15.0
marshmallow-sqlalchemy>=0.29.0

# 图片处理
Pillow>=9.0.0,<11.0.0
opencv-python>=4.8.0

# HTTP请求
requests>=2.31.0
urllib3>=2.1.0

# 工具库
python-dotenv>=1.0.0
click>=8.1.0
Werkzeug>=2.3.0
Jinja2>=3.1.0
itsdangerous>=2.1.0

# 日志处理
colorlog>=6.7.0

# 配置管理
python-decouple>=3.8

# 数据分析
numpy>=1.24.0
pandas>=2.0.0

# 机器学习
transformers>=4.35.0
torch>=2.0.0,<2.2.0
torchvision>=0.15.0,<0.17.0
accelerate>=0.24.0
sentencepiece>=0.1.99
protobuf>=3.20.0

# 缓存
cachetools>=5.3.0

# 配置文件验证
pydantic>=2.8.0

# 可选依赖 (安装可能会失败)
# bitsandbytes>=0.41.0
# auto-gptq>=0.7.0
# optimum>=1.16.0

# 开发工具
pytest>=7.4.0
black>=23.7.0
flake8>=6.1.0
isort>=5.12.0
"""
    
    with open('requirements-simplified.txt', 'w', encoding='utf-8') as f:
        f.write(simplified_requirements)
    
    print("✅ 已创建 requirements-simplified.txt 文件")

def test_imports():
    """测试关键模块导入"""
    print("\n正在测试关键模块导入...")
    
    test_modules = [
        ('flask', 'Flask'),
        ('PIL', 'Pillow'),
        ('torch', 'PyTorch'),
        ('transformers', 'Transformers'),
        ('numpy', 'NumPy'),
        ('pandas', 'Pandas')
    ]
    
    success_count = 0
    for module, name in test_modules:
        try:
            __import__(module)
            print(f"✅ {name} 导入成功")
            success_count += 1
        except ImportError as e:
            print(f"❌ {name} 导入失败: {e}")
    
    print(f"\n导入测试完成: {success_count}/{len(test_modules)} 个模块成功")
    return success_count >= len(test_modules) // 2  # 至少一半成功

def main():
    """主函数"""
    print("🚀 开始安装农业病虫害智能问答系统依赖")
    print("📍 当前目录:", os.getcwd())
    
    # 检查Python版本
    check_python_version()
    
    # 升级pip
    if not upgrade_pip():
        print("⚠️  pip升级失败，但继续安装...")
    
    # 安装核心依赖
    install_core_dependencies()
    
    # 安装机器学习依赖
    install_ml_dependencies()
    
    # 安装可选依赖
    install_optional_dependencies()
    
    # 创建简化版requirements文件
    create_requirements_simplified()
    
    # 测试导入
    if test_imports():
        print("\n🎉 依赖安装基本成功！")
        print("\n📋 使用说明:")
        print("1. 如果仍有模块导入失败，可以尝试使用 pip install -r requirements-simplified.txt")
        print("2. 或者手动安装失败的模块")
        print("3. 启动应用: python app.py")
    else:
        print("\n⚠️  部分依赖安装失败，请检查上述错误信息")
        print("💡 建议:")
        print("1. 使用 pip install -r requirements-simplified.txt")
        print("2. 或者分批安装: 先安装Web框架相关，再安装ML相关")
        print("3. 确保网络连接正常")

if __name__ == "__main__":
    main()