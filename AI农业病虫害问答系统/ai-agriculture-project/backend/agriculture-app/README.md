# 农产品病虫害智能问答系统

## 🚀 快速启动

### 方法一：使用启动脚本（推荐）
```bash
python start_app.py
```

### 方法二：直接启动
```bash
python app.py
```

## 📋 系统要求

- Python 3.8+
- 必要的依赖包（启动脚本会自动安装）

## 🔑 认证信息

**测试账号：**
- 手机号：`13800138000`
- 密码：`Test123456`
- 角色：farmer（农民用户）

## 🌐 服务地址

- **主服务地址**：http://localhost:5000
- **Web界面**：http://localhost:5000
- **API文档**：http://localhost:5000/api/v1
- **健康检查**：http://localhost:5000/health

## 📚 API端点

### 认证相关
- `POST /api/v1/auth/login` - 用户登录
- `POST /api/v1/auth/register` - 用户注册
- `GET /api/v1/auth/verify-token` - 验证令牌

### 问答功能
- `GET /api/v1/qa` - 问答API信息
- `POST /api/v1/qa/ask` - 智能问答
- `GET /api/v1/qa/history` - 问答历史

### 其他功能
- `GET /api/v1/recognize` - 图像识别
- `GET /api/v1/knowledge` - 知识库
- `GET /api/v1/user/profile` - 用户信息

## 🧪 使用示例

### 1. 获取认证令牌
```bash
curl -X POST http://localhost:5000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{
    "phone": "13800138000",
    "password": "Test123456"
  }'
```

### 2. 进行智能问答
```bash
# 将 <TOKEN> 替换为从登录响应中获取的令牌
curl -X POST http://localhost:5000/api/v1/qa/ask \
  -H "Authorization: Bearer <TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{
    "question": "小麦白粉病如何防治？",
    "type": "disease"
  }'
```

### 3. 查看问答历史
```bash
curl -X GET http://localhost:5000/api/v1/qa/history \
  -H "Authorization: Bearer <TOKEN>"
```

## 🤖 AI问答能力

### 支持的问题类型

1. **病虫害防治** (`disease`)
   - 病害识别特征
   - 发病规律和原因
   - 防治方法和建议
   - 预防措施

2. **施肥指导** (`fertilizer`)
   - 作物营养需求特点
   - 肥料选择建议
   - 施肥时间和方法
   - 注意事项

3. **种植技术** (`planting`)
   - 种植技术要点
   - 生长周期管理
   - 病虫害防治
   - 收获和储存

4. **气象服务** (`weather`)
   - 气象条件分析
   - 对农业生产的影响
   - 应对措施
   - 预防建议

### 示例问题
- "小麦白粉病如何防治？"
- "玉米施肥的最佳时间是什么时候？"
- "水稻种植密度多少合适？"
- "干旱天气对作物有什么影响？"

## 🛠️ 测试工具

### 快速测试
```bash
# 环境检查
python start_app.py --check-only

# 认证测试
python test_auth.py

# 完整功能测试
python test_qa_complete.py
```

### 用户管理
```bash
# 查看所有用户
python fix_auth.py list

# 重置密码
python fix_auth.py
```

## 📁 项目结构

```
backend/agriculture-app/
├── app.py                 # 主应用程序
├── start_app.py          # 启动脚本
├── config/               # 配置文件
├── api/                  # API路由
│   ├── auth.py          # 认证API
│   ├── qa.py            # 问答API
│   ├── user.py          # 用户管理API
│   └── ...
├── utils/                # 工具模块
│   ├── database.py      # 数据库工具
│   ├── response.py      # 响应格式化
│   └── validators.py    # 数据验证
├── templates/            # HTML模板
├── uploads/              # 文件上传目录
├── logs/                 # 日志文件
└── instance/             # 数据库文件
```

## 🔧 常见问题

### Q: 启动时提示"No module named 'flask'"
A: 运行启动脚本会自动安装依赖：
```bash
python start_app.py
```

### Q: 认证失败401错误
A: 使用提供的测试账号信息进行登录，或运行：
```bash
python fix_auth.py
```

### Q: 数据库连接问题
A: 系统默认使用SQLite数据库，会自动创建和初始化。

### Q: 端口被占用
A: 修改 [`app.py`](app.py:160) 中的端口号，或停止占用5000端口的其他服务。

## 📞 联系支持

如果遇到问题，请检查：
1. Python版本是否为3.8+
2. 网络连接是否正常（用于AI API调用）
3. 查看日志文件：`logs/app.log`

## 📄 许可证

本项目为农产品智能农业技术支持系统，旨在为农业从业者提供专业的病虫害防治和种植技术指导。