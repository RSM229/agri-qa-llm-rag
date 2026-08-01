"""
农产品病虫害智能问答系统 - 智能问答API
实现自然语言问答、知识检索等功能
支持DeepSeek模型调用
集成RAG（检索增强生成）技术
"""

import os
import requests
import logging
from flask import Blueprint, request, jsonify, current_app
from flask_jwt_extended import jwt_required, get_jwt_identity
from utils.response import success_response, error_response, validation_error_response

logger = logging.getLogger(__name__)

qa_bp = Blueprint('qa', __name__)

# DeepSeek API配置
DEEPSEEK_API_URL = 'https://api.deepseek.com/v1/chat/completions'
DEEPSEEK_MODEL = 'deepseek-chat'

def retrieve_knowledge(question, question_type='disease', top_k=3):
    """从知识库中检索相关知识（RAG检索阶段）"""
    try:
        from utils.database import search_knowledge
        
        keywords = extract_keywords(question)
        
        all_results = []
        
        for keyword in keywords[:5]:
            results, _ = search_knowledge(keyword, category=question_type if question_type != 'general' else None)
            all_results.extend(results)
        
        results, _ = search_knowledge(question, category=question_type if question_type != 'general' else None)
        all_results.extend(results)
        
        seen_disease_names = set()
        unique_results = []
        for r in all_results:
            if r.disease_name not in seen_disease_names:
                seen_disease_names.add(r.disease_name)
                unique_results.append(r)
        
        unique_results = unique_results[:top_k]
        
        if not unique_results:
            logger.info("知识库未找到相关知识，将使用通用知识回答")
            return None, []
        
        context_parts = []
        for i, knowledge in enumerate(unique_results, 1):
            treatments_text = ""
            if knowledge.treatments:
                import json
                if isinstance(knowledge.treatments, str):
                    try:
                        treatments = json.loads(knowledge.treatments)
                        for t in treatments:
                            treatments_text += f"- {t.get('name', '')}: {t.get('description', '')}\n"
                    except:
                        treatments_text = str(knowledge.treatments)
                else:
                    for t in knowledge.treatments:
                        treatments_text += f"- {t.get('name', '')}: {t.get('description', '')}\n"
            
            context_part = f"""【参考知识{i}】
病害名称：{knowledge.disease_name}
类别：{knowledge.category}
严重程度：{knowledge.severity}
描述：{knowledge.description}
防治方法：{treatments_text}
"""
            context_parts.append(context_part)
        
        context = "\n".join(context_parts)
        logger.info(f"从知识库检索到 {len(unique_results)} 条相关知识")
        
        return context, [k.disease_name for k in unique_results]
        
    except Exception as e:
        logger.error(f"知识库检索失败: {e}")
        return None, []

def extract_keywords(text):
    """提取文本中的关键词（简化版NLP）"""
    try:
        import jieba
        
        stop_words = {'的', '是', '在', '有', '和', '了', '我', '你', '他', '她', '它', '这', '那', '什么', '怎么', '如何', '为什么', '吗', '呢', '啊', '吧', '要', '会', '可以', '能', '不', '也', '都', '就', '还', '又', '更', '很', '太', '从', '到', '与', '及', '等', '等一下'}
        
        words = jieba.cut(text)
        
        keywords = []
        for word in words:
            if len(word) >= 2 and word not in stop_words:
                keywords.append(word)
        
        return keywords
    except ImportError:
        logger.warning("jieba库未安装，使用简单关键词提取")
        
        import re
        pattern = re.compile(r'[\u4e00-\u9fff]{2,}')
        keywords = pattern.findall(text)
        
        stop_words = {'的', '是', '在', '有', '和', '了', '我', '你', '他', '她', '它', '这', '那', '什么', '怎么', '如何', '为什么', '吗', '呢', '啊', '吧', '要', '会', '可以', '能', '不', '也', '都', '就', '还', '又', '更', '很', '太', '从', '到', '与', '及', '等'}
        keywords = [k for k in keywords if k not in stop_words]
        
        return keywords
    except Exception as e:
        logger.error(f"关键词提取失败: {e}")
        return []

def call_deepseek_api(question, question_type='disease'):
    """调用DeepSeek API进行智能问答（集成RAG）"""
    try:
        # RAG检索阶段：从知识库中检索相关知识
        retrieved_context, related_knowledge = retrieve_knowledge(question, question_type)
        
        # 检查是否使用本地模型
        use_local_model = os.getenv('DEEPSEEK_USE_LOCAL_MODEL', 'false').lower() in ['true', '1', 'yes']
        model_path = os.getenv('DEEPSEEK_MODEL_PATH')
        
        if use_local_model and model_path and os.path.exists(model_path):
            logger.info(f"使用本地DeepSeek模型: {model_path}")
            return call_local_deepseek_model(question, question_type, retrieved_context)
        
        # 从配置中获取API密钥
        from flask import current_app
        api_key = current_app.config.get('DEEPSEEK_API_KEY') or os.getenv('DEEPSEEK_API_KEY')
        logger.debug(f"DEEPSEEK_API_KEY = {api_key[:10] if api_key else 'None'}...")
        
        if not api_key:
            return {
                'success': False,
                'error': 'DeepSeek API密钥未配置，且本地模型不可用。请联系管理员设置DEEPSEEK_API_KEY环境变量或配置本地模型'
            }
        
        # 根据问题类型构建系统提示词（集成RAG）
        base_prompts = {
            'disease': """你是一位专业的农业病虫害防治专家。请根据用户的问题提供准确、实用的农业病虫害防治建议。""",
            'fertilizer': """你是一位专业的农业施肥专家。请根据用户的问题提供科学的施肥建议。""",
            'planting': """你是一位专业的农业种植技术专家。请根据用户的问题提供专业的种植技术指导。""",
            'weather': """你是一位专业的农业气象专家。请根据用户的问题提供农业气象方面的建议。"""
        }
        
        base_prompt = base_prompts.get(question_type, base_prompts['disease'])
        
        if retrieved_context:
            system_prompt = f"""{base_prompt}

你拥有以下参考知识库，请根据这些知识回答用户问题：

{retrieved_context}

回答要求：
1. 优先使用参考知识库中的信息进行回答
2. 如果知识库中有多种防治方法，请分别说明化学防治、生物防治和农业防治
3. 如果参考知识库没有相关信息，可以结合你的专业知识回答，但需要注明"根据通用知识"
4. 回答要通俗易懂，适合农业从业者理解
5. 最后可以提供相关知识的来源提示"""
        else:
            system_prompt = f"""{base_prompt}

回答应该包括：
1. 问题分析
2. 专业建议
3. 操作步骤
4. 注意事项

请用中文回答，语言要通俗易懂，适合农业从业者理解。"""
        
        headers = {
            'Authorization': f'Bearer {api_key}',
            'Content-Type': 'application/json'
        }
        
        data = {
            'model': DEEPSEEK_MODEL,
            'messages': [
                {
                    'role': 'system',
                    'content': system_prompt
                },
                {
                    'role': 'user',
                    'content': question
                }
            ],
            'temperature': 0.7,
            'max_tokens': 2000,
            'stream': False
        }
        
        response = requests.post(DEEPSEEK_API_URL, headers=headers, json=data, timeout=60)
        response.raise_for_status()
        
        result = response.json()
        raw_answer = result['choices'][0]['message']['content']
        
        # 清理Markdown格式符号
        cleaned_answer = clean_markdown_formatting(raw_answer)
        
        # 生成相关问题建议
        related_questions = generate_related_questions(question, question_type)
        
        return {
            'success': True,
            'answer': cleaned_answer,
            'relatedQuestions': related_questions,
            'model': 'DeepSeek',
            'usage': result.get('usage', {}),
            'retrievedKnowledge': related_knowledge,
            'hasRetrievedKnowledge': len(related_knowledge) > 0
        }
        
    except requests.RequestException as e:
        logger.error(f"DeepSeek API调用失败: {e}")
        return {
            'success': False,
            'error': f"API调用失败: {str(e)}"
        }
    except Exception as e:
        logger.error(f"DeepSeek API处理失败: {e}")
        return {
            'success': False,
            'error': f"处理失败: {str(e)}"
        }

def call_local_deepseek_model(question, question_type='disease', retrieved_context=None):
    """调用本地DeepSeek模型进行智能问答"""
    try:
        from utils.model_manager import get_model_manager
        from PIL import Image, ImageDraw, ImageFont
        import io
        
        print(f"使用本地DeepSeek模型回答问题: {question}")
        
        # 构建提示词
        system_prompts = {
            'disease': """你是一位专业的农业病虫害防治专家。请根据用户的问题提供准确、实用的农业病虫害防治建议。
        
回答应该包括：
1. 病害识别特征
2. 发病规律和原因
3. 防治方法和建议
4. 预防措施

请用中文回答，语言要通俗易懂，适合农业从业者理解。""",
            'fertilizer': """你是一位专业的农业施肥专家。请根据用户的问题提供科学的施肥建议。

回答应该包括：
1. 作物营养需求特点
2. 肥料选择建议
3. 施肥时间和方法
4. 注意事项

请用中文回答，语言要通俗易懂，适合农业从业者理解。""",
            'planting': """你是一位专业的农业种植技术专家。请根据用户的问题提供专业的种植技术指导。

回答应该包括：
1. 种植技术要点
2. 生长周期管理
3. 病虫害防治
4. 收获和储存

请用中文回答，语言要通俗易懂，适合农业从业者理解。""",
            'weather': """你是一位专业的农业气象专家。请根据用户的问题提供农业气象方面的建议。

回答应该包括：
1. 气象条件分析
2. 对农业生产的影响
3. 应对措施
4. 预防建议

请用中文回答，语言要通俗易懂，适合农业从业者理解。"""
        }
        
        base_prompt = system_prompts.get(question_type, system_prompts['disease'])
        
        if retrieved_context:
            system_prompt = f"""{base_prompt}

你拥有以下参考知识库，请根据这些知识回答用户问题：

{retrieved_context}

回答要求：
1. 优先使用参考知识库中的信息进行回答
2. 如果知识库中有多种防治方法，请分别说明化学防治、生物防治和农业防治
3. 如果参考知识库没有相关信息，可以结合你的专业知识回答
4. 回答要通俗易懂，适合农业从业者理解"""
        else:
            system_prompt = base_prompt
        
        full_question = f"{system_prompt}\n\n用户问题：{question}"
        
        # 创建一个简单的文本图像来传递问题
        img = Image.new('RGB', (800, 600), color='white')
        draw = ImageDraw.Draw(img)
        
        try:
            font = ImageFont.load_default()
        except:
            font = None
        
        # 将文本分行绘制
        y_position = 50
        max_width = 750
        line_height = 30
        
        def wrap_text(text, font, max_width):
            lines = []
            words = text.split()
            current_line = []
            
            for word in words:
                test_line = ' '.join(current_line + [word])
                try:
                    bbox = draw.textbbox((0, 0), test_line, font=font)
                    text_width = bbox[2] - bbox[0]
                except:
                    text_width = len(test_line) * 10
                
                if text_width <= max_width:
                    current_line.append(word)
                else:
                    if current_line:
                        lines.append(' '.join(current_line))
                        current_line = [word]
                    else:
                        lines.append(word)
            
            if current_line:
                lines.append(' '.join(current_line))
            
            return lines
        
        lines = wrap_text(full_question, font, max_width)
        
        for line in lines:
            if y_position > 550:
                break
            draw.text((50, y_position), line, fill='black', font=font)
            y_position += line_height
        
        # 将图像转换为字节
        img_byte_arr = io.BytesIO()
        img.save(img_byte_arr, format='PNG')
        img_byte_arr.seek(0)
        
        # 使用模型管理器调用默认模型
        manager = get_model_manager()
        
        result = manager.recognize_image(
            image=img_byte_arr.getvalue(),
            task_type='general'
        )
        
        if result.get('success', False):
            answer = result.get('raw_response', '无法获取回答')
            cleaned_answer = clean_markdown_formatting(answer)
            related_questions = generate_related_questions(question, question_type)
            
            return {
                'success': True,
                'answer': cleaned_answer,
                'relatedQuestions': related_questions,
                'model': 'Local DeepSeek',
                'usage': {}
            }
        else:
            return {
                'success': False,
                'error': f"本地模型调用失败: {result.get('error', '未知错误')}"
            }
            
    except Exception as e:
        print(f"本地DeepSeek模型调用失败: {e}")
        return {
            'success': False,
            'error': f"本地模型处理失败: {str(e)}"
        }


def clean_markdown_formatting(text):
    """清理文本中的Markdown格式符号"""
    import re
    
    # 移除标题标记 (# ## ### 等)
    text = re.sub(r'^#{1,6}\s*', '', text, flags=re.MULTILINE)
    
    # 移除列表标记 (* - +)
    text = re.sub(r'^[\*\-\+]\s*', '', text, flags=re.MULTILINE)
    
    # 移除数字列表标记
    text = re.sub(r'^\d+\.\s*', '', text, flags=re.MULTILINE)
    
    # 移除粗体和斜体标记
    text = re.sub(r'\*\*(.*?)\*\*', r'\1', text)  # **粗体**
    text = re.sub(r'\*(.*?)\*', r'\1', text)      # *斜体*
    
    # 移除代码块标记
    text = re.sub(r'```[\s\S]*?```', '', text)    # ```代码块```
    text = re.sub(r'`(.*?)`', r'\1', text)        # `行内代码`
    
    # 移除链接标记，保留文本
    text = re.sub(r'\[([^\]]+)\]\([^\)]+\)', r'\1', text)
    
    # 清理多余的空行
    text = re.sub(r'\n\s*\n', '\n\n', text)
    
    # 移除行首行尾空格
    text = '\n'.join(line.strip() for line in text.split('\n'))
    
    return text.strip()

def generate_related_questions(question, question_type):
    """根据用户问题生成相关问题"""
    # 这里可以根据问题类型和内容动态生成相关问题
    related_questions_map = {
        'disease': [
            '如何预防这种病害？',
            '这种病害的早期症状是什么？',
            '有什么生物防治方法？',
            '化学防治应该注意什么？'
        ],
        'fertilizer': [
            '施肥的最佳时间是什么时候？',
            '如何判断作物缺肥？',
            '有机肥和化肥如何配合使用？',
            '过量施肥有什么危害？'
        ],
        'planting': [
            '这种作物的种植密度是多少？',
            '什么时候播种最合适？',
            '如何提高产量？',
            '有什么新品种推荐？'
        ],
        'weather': [
            '这种天气对作物有什么影响？',
            '如何应对恶劣天气？',
            '什么时候适合田间作业？',
            '如何做好气象灾害预防？'
        ]
    }
    
    return related_questions_map.get(question_type, [
        '还有其他相关问题吗？',
        '需要更详细的信息吗？'
    ])


@qa_bp.route('', methods=['GET'])
def qa_info():
    """问答API信息 - 无需认证"""
    return success_response(
        data={
            'name': '智能问答API',
            'version': '1.0.0',
            'endpoints': {
                'ask': '/ask (POST)',
                'history': '/history (GET)'
            }
        },
        message="问答API正常"
    )


@qa_bp.route('/ask', methods=['POST'])
@jwt_required(optional=True)
def ask_question():
    """智能问答接口 - 支持DeepSeek模型（支持游客模式）"""
    try:
        data = request.get_json()
        if not data:
            return error_response(message="请求数据不能为空")
        
        question = data.get('question')
        question_type = data.get('type', 'disease')
        
        if not question:
            return validation_error_response(message="问题不能为空")
        
        # 调用DeepSeek API
        result = call_deepseek_api(question, question_type)
        
        if result['success']:
            return success_response(
                data={
                    'answer': result['answer'],
                    'relatedQuestions': result['relatedQuestions'],
                    'model': result['model'],
                    'usage': result['usage']
                },
                message="回答成功"
            )
        else:
            return error_response(message=f"AI模型调用失败: {result['error']}")
            
    except Exception as e:
        return error_response(message=f"服务器内部错误: {str(e)}")


@qa_bp.route('/history', methods=['GET'])
@jwt_required()
def get_qa_history():
    """获取问答历史接口"""
    return success_response(
        data={
            'list': [],
            'pagination': {
                'page': 1,
                'pageSize': 10,
                'total': 0,
                'totalPages': 0,
                'hasNext': False,
                'hasPrev': False
            }
        },
        message="查询成功"
    )