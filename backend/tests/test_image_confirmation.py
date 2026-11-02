from app.services.ai.image_diagnosis import image_confirmation


def test_high_score_is_not_proof_of_supported_plant():
    result = image_confirmation({'confidence': .999}, {'passed': True})
    assert result['recognition_status'] == 'needs_confirmation'
    assert result['scope_status'] == 'unverified'
    assert '高分也不能证明' in result['message']


def test_low_score_requests_details_without_naming_a_disease():
    result = image_confirmation({'confidence': .2, 'disease': '稻瘟病'}, {'passed': True})
    assert '候选识别分数较低' in result['message']
    assert '稻瘟病' not in result['message']


def test_bad_quality_requests_retake_even_with_high_score():
    result = image_confirmation({'confidence': .99}, {'passed': False})
    assert result['recognition_status'] == 'needs_better_image'
    assert '全株和受损部位近照' in result['message']
