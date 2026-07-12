#!/usr/bin/env python3
"""
知识库批量初始化脚本
用于批量导入病虫害知识数据
"""

import json
import uuid
from datetime import datetime
from app import create_app
from utils.database import create_knowledge, db

def create_sample_knowledge_data():
    """创建示例知识库数据"""
    
    # 水稻病害知识
    rice_diseases = [
        {
            "disease_name": "稻瘟病",
            "description": "稻瘟病是由稻瘟病菌引起的真菌性病害，主要危害水稻叶片、茎秆和穗部。叶片上出现梭形病斑，中央灰白色，边缘褐色，严重时叶片枯死。穗部受害导致谷粒不饱满，甚至白穗。",
            "treatments": [
                {
                    "type": "chemical",
                    "name": "三环唑",
                    "description": "每亩用20%三环唑可湿性粉剂100克，兑水50公斤喷雾。具有保护作用，应在发病前或发病初期使用。",
                    "timing": "发病初期使用，7-10天一次，连续2-3次。"
                },
                {
                    "type": "chemical",
                    "name": "富士一号",
                    "description": "每亩用40%富士一号乳油75-100毫升，兑水50公斤喷雾。具有治疗和保护双重作用。",
                    "timing": "发病初期使用，7天一次，连续2-3次。"
                },
                {
                    "type": "biological",
                    "name": "枯草芽孢杆菌",
                    "description": "每亩用10亿活芽孢/克枯草芽孢杆菌可湿性粉剂100克，兑水50公斤喷雾。生物农药，安全环保。",
                    "timing": "发病前或发病初期使用，7天一次。"
                },
                {
                    "type": "agricultural",
                    "name": "农业防治",
                    "description": "选用抗病品种，合理密植，科学施肥，避免偏施氮肥，及时清除病株。",
                    "timing": "水稻种植前和生长期。"
                }
            ],
            "images": [
                {
                    "url": "/images/diseases/rice_blast_1.jpg",
                    "description": "稻瘟病叶片症状"
                },
                {
                    "url": "/images/diseases/rice_blast_2.jpg",
                    "description": "稻瘟病穗部症状"
                }
            ],
            "category": "真菌性病害",
            "severity": "高"
        },
        {
            "disease_name": "纹枯病",
            "description": "水稻纹枯病是由立枯丝核菌引起的真菌性病害，主要危害水稻叶鞘和叶片。叶鞘上出现云纹状病斑，边缘褐色，中央灰白色，严重时叶片枯死，植株倒伏。",
            "treatments": [
                {
                    "type": "chemical",
                    "name": "井冈霉素",
                    "description": "每亩用5%井冈霉素水剂100-150毫升，兑水50公斤喷雾。特效治疗剂，对纹枯病有很好的防治效果。",
                    "timing": "发病初期使用，7-10天一次，连续2-3次。"
                },
                {
                    "type": "chemical",
                    "name": "己唑醇",
                    "description": "每亩用5%己唑醇悬浮剂40-60毫升，兑水50公斤喷雾。内吸性杀菌剂，具有保护和治疗作用。",
                    "timing": "发病初期使用，10天一次，连续2次。"
                },
                {
                    "type": "biological",
                    "name": "木霉菌",
                    "description": "每亩用5亿活孢子/克木霉菌可湿性粉剂150克，兑水50公斤喷雾。生防菌，能有效抑制病原菌生长。",
                    "timing": "发病前或发病初期使用，10天一次。"
                },
                {
                    "type": "agricultural",
                    "name": "农业防治",
                    "description": "合理密植，控制氮肥用量，及时烤田，增强植株抗病能力。",
                    "timing": "水稻分蘖末期至孕穗期。"
                }
            ],
            "images": [
                {
                    "url": "/images/diseases/rice_sheath_blight_1.jpg",
                    "description": "纹枯病叶鞘症状"
                }
            ],
            "category": "真菌性病害",
            "severity": "中"
        }
    ]
    
    # 水稻虫害知识
    rice_pests = [
        {
            "disease_name": "稻飞虱",
            "description": "稻飞虱是水稻的主要害虫之一，以吸食水稻汁液为生。成虫和若虫群集在稻株基部，危害严重时导致水稻枯死，同时传播病毒病。",
            "treatments": [
                {
                    "type": "chemical",
                    "name": "吡虫啉",
                    "description": "每亩用10%吡虫啉可湿性粉剂20克，兑水50公斤喷雾。内吸性杀虫剂，对飞虱有很好的防治效果。",
                    "timing": "害虫发生初期，7-10天一次。"
                },
                {
                    "type": "chemical",
                    "name": "噻虫嗪",
                    "description": "每亩用25%噻虫嗪水分散粒剂8克，兑水50公斤喷雾。新型杀虫剂，具有内吸和触杀作用。",
                    "timing": "害虫发生初期，10-14天一次。"
                },
                {
                    "type": "biological",
                    "name": "球孢白僵菌",
                    "description": "每亩用100亿活孢子/克球孢白僵菌可湿性粉剂100克，兑水50公斤喷雾。生物杀虫剂，环保安全。",
                    "timing": "害虫发生初期，7天一次。"
                },
                {
                    "type": "agricultural",
                    "name": "农业防治",
                    "description": "合理密植，避免过量施氮肥，保持田间通风透光，及时清除田边杂草。",
                    "timing": "水稻种植前和生长期。"
                }
            ],
            "images": [
                {
                    "url": "/images/pests/rice_planthopper_1.jpg",
                    "description": "稻飞虱成虫"
                }
            ],
            "category": "虫害",
            "severity": "中"
        },
        {
            "disease_name": "二化螟",
            "description": "二化螟是水稻的主要钻蛀性害虫，幼虫蛀入水稻茎秆危害，造成枯心苗、白穗和虫伤株，严重影响水稻产量。",
            "treatments": [
                {
                    "type": "chemical",
                    "name": "杀虫双",
                    "description": "每亩用18%杀虫双水剂200毫升，兑水50公斤喷雾。对螟虫有特效，具有内吸和触杀作用。",
                    "timing": "卵孵化盛期至幼虫钻蛀前，7-10天一次。"
                },
                {
                    "type": "chemical",
                    "name": "阿维菌素",
                    "description": "每亩用5%阿维菌素乳油30毫升，兑水50公斤喷雾。生物源杀虫剂，对钻蛀性害虫效果好。",
                    "timing": "幼虫发生初期，7-10天一次。"
                },
                {
                    "type": "biological",
                    "name": "苏云金杆菌",
                    "description": "每亩用16000国际单位/毫克苏云金杆菌可湿性粉剂100克，兑水50公斤喷雾。生物杀虫剂，专一性强。",
                    "timing": "卵孵化盛期，5-7天一次。"
                },
                {
                    "type": "agricultural",
                    "name": "农业防治",
                    "description": "处理稻茬，消灭越冬虫源，适时灌水杀蛹，种植抗虫品种。",
                    "timing": "水稻收获后和种植前。"
                }
            ],
            "images": [
                {
                    "url": "/images/pests/rice_stem_borer_1.jpg",
                    "description": "二化螟幼虫"
                }
            ],
            "category": "虫害",
            "severity": "高"
        }
    ]
    
    # 小麦病害知识
    wheat_diseases = [
        {
            "disease_name": "小麦条锈病",
            "description": "小麦条锈病是由条锈菌引起的真菌性病害，主要危害小麦叶片。叶片上出现鲜黄色条状病斑，后期表皮破裂散出黄色粉末，严重时叶片早枯。",
            "treatments": [
                {
                    "type": "chemical",
                    "name": "粉锈宁",
                    "description": "每亩用15%粉锈宁可湿性粉剂100克，兑水50公斤喷雾。内吸性杀菌剂，对锈病特效。",
                    "timing": "发病初期使用，10-15天一次，连续2-3次。"
                },
                {
                    "type": "chemical",
                    "name": "烯唑醇",
                    "description": "每亩用12.5%烯唑醇可湿性粉剂30克，兑水50公斤喷雾。高效内吸性杀菌剂，具有保护治疗作用。",
                    "timing": "发病初期使用，15天一次，连续2次。"
                },
                {
                    "type": "agricultural",
                    "name": "农业防治",
                    "description": "选用抗病品种，合理密植，避免偏施氮肥，及时清除自生麦苗。",
                    "timing": "小麦种植前和生长期。"
                }
            ],
            "images": [
                {
                    "url": "/images/diseases/wheat_stripe_rust_1.jpg",
                    "description": "小麦条锈病症状"
                }
            ],
            "category": "真菌性病害",
            "severity": "高"
        }
    ]
    
    # 玉米病害知识
    corn_diseases = [
        {
            "disease_name": "玉米大斑病",
            "description": "玉米大斑病是由大斑病菌引起的真菌性病害，主要危害玉米叶片。叶片上出现长梭形病斑，灰褐色，有明显的轮纹，严重时叶片枯死。",
            "treatments": [
                {
                    "type": "chemical",
                    "name": "代森锰锌",
                    "description": "每亩用70%代森锰锌可湿性粉剂175克，兑水50公斤喷雾。保护性杀菌剂，广谱高效。",
                    "timing": "发病初期使用，10-15天一次，连续3-4次。"
                },
                {
                    "type": "chemical",
                    "name": "甲基硫菌灵",
                    "description": "每亩用70%甲基硫菌灵可湿性粉剂100克，兑水50公斤喷雾。内吸性杀菌剂，具有保护和治疗作用。",
                    "timing": "发病初期使用，7-10天一次，连续2-3次。"
                },
                {
                    "type": "agricultural",
                    "name": "农业防治",
                    "description": "选用抗病品种，合理密植，避免连作，及时清除病株残体。",
                    "timing": "玉米种植前和生长期。"
                }
            ],
            "images": [
                {
                    "url": "/images/diseases/corn_northern_leaf_blight_1.jpg",
                    "description": "玉米大斑病症状"
                }
            ],
            "category": "真菌性病害",
            "severity": "中"
        }
    ]
    
    # 蔬菜病害知识
    vegetable_diseases = [
        {
            "disease_name": "番茄晚疫病",
            "description": "番茄晚疫病是由疫霉菌引起的真菌性病害，危害番茄叶片、茎秆和果实。叶片上出现暗绿色水渍状病斑，后期变黑褐色，潮湿时病部生白色霉层。",
            "treatments": [
                {
                    "type": "chemical",
                    "name": "甲霜灵",
                    "description": "每亩用25%甲霜灵可湿性粉剂50克，兑水50公斤喷雾。内吸性杀菌剂，对疫病特效。",
                    "timing": "发病初期使用，7-10天一次，连续3-4次。"
                },
                {
                    "type": "chemical",
                    "name": "烯酰吗啉",
                    "description": "每亩用72%烯酰吗啉锰锌可湿性粉剂80克，兑水50公斤喷雾。高效内吸性杀菌剂。",
                    "timing": "发病初期使用，7天一次，连续3-4次。"
                },
                {
                    "type": "agricultural",
                    "name": "农业防治",
                    "description": "选用抗病品种，避免连作，控制湿度，加强通风，及时清除病株。",
                    "timing": "番茄种植前和生长期。"
                }
            ],
            "images": [
                {
                    "url": "/images/diseases/tomato_late_blight_1.jpg",
                    "description": "番茄晚疫病症状"
                }
            ],
            "category": "真菌性病害",
            "severity": "高"
        }
    ]
    
    # 合并所有知识数据
    all_knowledge = rice_diseases + rice_pests + wheat_diseases + corn_diseases + vegetable_diseases
    
    return all_knowledge

def init_knowledge_base():
    """初始化知识库"""
    try:
        print("开始初始化知识库...")
        
        # 获取知识库数据
        knowledge_data_list = create_sample_knowledge_data()
        
        # 创建知识库记录
        created_count = 0
        for knowledge_data in knowledge_data_list:
            # 添加创建时间和其他字段
            knowledge_data['knowledge_id'] = str(uuid.uuid4())
            knowledge_data['version'] = '1.0'
            knowledge_data['is_active'] = True
            knowledge_data['create_time'] = datetime.now()
            knowledge_data['update_time'] = datetime.now()
            
            # 创建记录
            knowledge = create_knowledge(knowledge_data)
            if knowledge:
                created_count += 1
                print(f"成功创建知识: {knowledge.disease_name} ({knowledge.category})")
        
        print(f"\n知识库初始化完成！共创建 {created_count} 条知识记录。")
        
        return True
        
    except Exception as e:
        print(f"知识库初始化失败: {e}")
        return False

def main():
    """主函数"""
    print("=== 农产品病虫害知识库初始化工具 ===\n")
    
    # 创建应用上下文
    app = create_app()
    
    # 初始化知识库
    with app.app_context():
        success = init_knowledge_base()
    
    if success:
        print("\n[成功] 知识库初始化成功！")
    else:
        print("\n[失败] 知识库初始化失败！")

if __name__ == "__main__":
    main()