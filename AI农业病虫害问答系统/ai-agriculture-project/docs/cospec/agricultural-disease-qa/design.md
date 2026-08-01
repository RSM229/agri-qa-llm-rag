# 架构设计文档 - 农产品病虫害智能问答系统

## 1. 架构概述

### 1.1 架构目标

* **可扩展性**: 支持用户量从初期试点到大规模推广的平滑扩展，支持新增农作物种类和病虫害类型的灵活扩展
* **高可用性**: 系统核心服务可用性达到99.9%，确保农民随时获取病虫害识别和防治服务
* **可维护性**: 采用模块化设计，支持各组件独立升级和维护，降低系统维护成本

### 1.2 架构原则

* **单一职责原则**: 每个服务模块专注于特定功能边界，职责清晰明确
* **开闭原则**: 对扩展开放，对修改关闭，通过接口和抽象支持功能扩展
* **里氏替换原则**: 子类能够替换父类，保证系统行为的正确性和一致性
* **接口隔离原则**: 使用最小接口设计，避免接口污染，降低耦合度
* **依赖倒置原则**: 高层模块不依赖低层模块，依赖抽象而非具体实现

## 2. 系统架构

### 2.1 整体架构图

```mermaid
graph TB
    subgraph 客户端层
        A[移动应用]
        B[Web应用]
        C[管理后台]
    end

    subgraph API网关层
        D[API网关]
        E[负载均衡器]
    end

    subgraph 应用服务层
        F[用户服务]
        G[图像识别服务]
        H[智能问答服务]
        I[知识库服务]
        J[历史记录服务]
    end

    subgraph AI服务层
        K[图像识别模型]
        L[自然语言处理模型]
        M[知识检索引擎]
    end

    subgraph 数据层
        N[用户数据库]
        O[知识库数据库]
        P[图像存储]
        Q[缓存服务]
    end

    A --> D
    B --> D
    C --> D
    D --> E
    E --> F
    E --> G
    E --> H
    E --> I
    E --> J
    G --> K
    H --> L
    H --> M
    I --> M
    F --> N
    G --> P
    H --> O
    I --> O
    J --> N
    J --> O
    F --> Q
    G --> Q
    H --> Q
```

### 2.2 架构分层

#### 2.2.1 客户端层

* **移动应用**: 基于React Native开发的跨平台移动应用，支持iOS和Android
* **Web应用**: 基于React开发的响应式Web应用，支持PC和移动浏览器
* **管理后台**: 基于Vue.js开发的管理界面，供农业专家和系统管理员使用

#### 2.2.2 API网关层

* **API网关**: 统一的API入口，负责路由分发、认证授权、限流熔断
* **负载均衡器**: 分发请求到多个服务实例，提高系统可用性和性能

#### 2.2.3 应用服务层

* **微服务架构**: 采用微服务架构，服务间通过RESTful API和消息队列通信
* **服务拆分原则**: 按业务领域和功能边界拆分，确保服务内聚性

#### 2.2.4 AI服务层

* **图像识别模型**: 基于深度学习的病虫害图像识别模型
* **自然语言处理模型**: 支持农业领域问答的NLP模型
* **知识检索引擎**: 基于向量数据库的专业知识检索系统

#### 2.2.5 数据层

* **主数据库**: MySQL关系型数据库，存储用户信息、知识库结构化数据
* **缓存策略**: Redis缓存，提高热点数据访问速度
* **图像存储**: 对象存储服务，存储用户上传的病虫害图片

## 3. 服务设计

### 3.1 服务拆分

| 服务名称 | 职责 | 技术栈 | 数据库 |
|----------|------|--------|--------|
| 用户服务 | 用户注册、登录、信息管理 | Spring Boot + MySQL | MySQL |
| 图像识别服务 | 图片上传、预处理、AI识别 | Python + TensorFlow | 对象存储 |
| 智能问答服务 | 自然语言问答、知识检索 | Python + BERT | 向量数据库 |
| 知识库服务 | 病虫害知识管理、版本控制 | Spring Boot + MySQL | MySQL |
| 历史记录服务 | 用户历史记录管理、查询 | Spring Boot + MySQL | MySQL |

### 3.2 服务间通信

#### 3.2.1 同步通信

* **协议**: RESTful API，使用HTTP/HTTPS协议
* **数据格式**: JSON格式，支持数据压缩
* **负载均衡**: 基于Nginx的负载均衡，支持轮询和最少连接数策略

#### 3.2.2 异步通信

* **消息队列**: RabbitMQ消息队列，处理耗时操作和系统解耦
* **事件驱动架构**: 基于发布-订阅模式的事件驱动架构
* **应用场景**: 图片上传处理、知识库更新通知、用户行为日志收集

### 3.3 API设计

#### 3.3.1 用户认证API

* **URL**: `/api/v1/auth/login`

* **Method**: POST
* **描述**: 用户登录认证
* **请求参数**:

  ```json
  {
    "phone": "string, 手机号",
    "password": "string, 密码"
  }
  ```

* **响应格式**:

  ```json
  {
    "code": 200,
    "data": {
      "token": "string, 访问令牌",
      "userId": "string, 用户ID",
      "role": "string, 用户角色"
    },
    "message": "登录成功"
  }
  ```

#### 3.3.2 图像识别API

* **URL**: `/api/v1/recognition/identify`

* **Method**: POST
* **描述**: 病虫害图像识别
* **请求参数**:

  ```json
  {
    "image": "base64, 图片数据",
    "cropType": "string, 农作物类型"
  }
  ```

* **响应格式**:

  ```json
  {
    "code": 200,
    "data": {
      "diseaseId": "string, 病虫害ID",
      "diseaseName": "string, 病虫害名称",
      "confidence": "number, 置信度",
      "suggestions": "array, 防治建议"
    },
    "message": "识别成功"
  }
  ```

#### 3.3.3 智能问答API

* **URL**: `/api/v1/qa/ask`

* **Method**: POST
* **描述**: 智能问答
* **请求参数**:

  ```json
  {
    "question": "string, 用户问题",
    "context": "object, 上下文信息"
  }
  ```

* **响应格式**:

  ```json
  {
    "code": 200,
    "data": {
      "answer": "string, 回答内容",
      "relatedQuestions": "array, 相关问题",
      "sources": "array, 知识来源"
    },
    "message": "回答成功"
  }
  ```

#### 3.3.4 知识库管理API

* **URL**: `/api/v1/knowledge/diseases`

* **Method**: POST
* **描述**: 添加病虫害知识
* **请求参数**:

  ```json
  {
    "name": "string, 病虫害名称",
    "description": "string, 症状描述",
    "treatments": "array, 防治方法",
    "images": "array, 相关图片"
  }
  ```

* **响应格式**:

  ```json
  {
    "code": 200,
    "data": {
      "diseaseId": "string, 病虫害ID",
      "version": "number, 版本号"
    },
    "message": "添加成功"
  }
  ```

## 4. 数据架构

### 4.1 数据存储策略

* **关系型数据库**: 存储用户信息、知识库结构化数据、历史记录等
* **NoSQL数据库**: 存储用户行为日志、系统监控数据等
* **向量数据库**: 存储知识向量和语义检索数据
* **对象存储**: 存储用户上传的图片和系统资源文件
* **缓存**: 存储用户会话、热点知识、API响应等

### 4.2 数据一致性

* **强一致性场景**: 用户认证、支付相关操作、知识库版本管理
* **最终一致性场景**: 用户行为统计、搜索索引更新、推荐系统数据同步

### 4.3 数据实体关系

```mermaid
erDiagram
    USER ||--o{ USER_IMAGE : 上传
    USER ||--o{ QA_RECORD : 发起
    USER ||--o{ RECOGNITION_RECORD : 识别
    USER ||--o{ FEEDBACK : 反馈
    
    USER_IMAGE ||--|| RECOGNITION_RECORD : 识别
    KNOWLEDGE ||--o{ RECOGNITION_RECORD : 识别结果
    KNOWLEDGE ||--o{ QA_RECORD : 知识来源
    
    USER {
        string userId PK
        string phone
        string password
        string role
        datetime createTime
        datetime updateTime
    }
    
    USER_IMAGE {
        string imageId PK
        string userId FK
        string imageUrl
        string cropType
        datetime uploadTime
    }
    
    RECOGNITION_RECORD {
        string recordId PK
        string userId FK
        string imageId FK
        string diseaseId FK
        float confidence
        datetime recognitionTime
    }
    
    QA_RECORD {
        string qaId PK
        string userId FK
        string question
        string answer
        string knowledgeId FK
        datetime qaTime
    }
    
    KNOWLEDGE {
        string knowledgeId PK
        string diseaseName
        string description
        array treatments
        array images
        string version
        datetime updateTime
    }
    
    FEEDBACK {
        string feedbackId PK
        string userId FK
        string recordId FK
        int rating
        string content
        datetime feedbackTime
    }