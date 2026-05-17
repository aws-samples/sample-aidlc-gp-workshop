"""All backend user-facing strings in {en, ko, ja, zh}."""

from __future__ import annotations

_STRINGS: dict[str, dict[str, str]] = {
    # -- poll handler --
    "welcome_message": {
        "en": (
            "Welcome to the AI Innovation Grand Prix, Team {team_name}!\n\n"
            "You're a startup competing for a Grand Prix AI strategy contract. Your mission: "
            "spec and build an AI Race Strategist that decides when to pit and which "
            "tyres to fit. The simulator scores every product \u2014 fastest total race "
            "time wins.\n\n"
            "Here's how it works:\n\n"
            "> **SPEC** \u2014 Define your product through a structured PRD process.\n"
            ">\n"
            "> **BUILD** \u2014 Our Race Engineer builds it using Test-Driven Development.\n"
            ">\n"
            "> **RACE** \u2014 Your product runs 24 Grand Prix. Best championship score wins.\n\n"
            "Hit **Start Specification Gathering** when you're ready."
        ),
        "ko": (
            "AI 이노베이션 그랑프리에 오신 것을 환영합니다, 팀 {team_name}!\n\n"
            "여러분은 그랑프리 AI 전략 계약을 두고 경쟁하는 스타트업입니다. 미션: "
            "언제 피트 스톱을 하고 어떤 타이어를 장착할지 결정하는 AI 레이스 전략가를 "
            "설계하고 구축하세요. 시뮬레이터가 모든 제품을 채점합니다 \u2014 가장 빠른 "
            "총 레이스 시간이 승리합니다.\n\n"
            "진행 방식:\n\n"
            "> **스펙** \u2014 구조화된 PRD 프로세스를 통해 제품을 정의합니다.\n"
            ">\n"
            "> **빌드** \u2014 레이스 엔지니어가 테스트 주도 개발로 구축합니다.\n"
            ">\n"
            "> **레이스** \u2014 제품이 24개 그랑프리를 실행합니다. 최고 챔피언십 점수가 승리합니다.\n\n"
            "준비되면 **스펙 수집 시작**을 눌러주세요."
        ),
        "ja": (
            "AI イノベーション・グランプリへようこそ、チーム {team_name}!\n\n"
            "あなたのチームはグランプリAI戦略契約を競うスタートアップです。ミッション: "
            "いつピットストップし、どのタイヤを装着するかを決定するAIレースストラテジストを "
            "設計・構築してください。シミュレーターが全製品を採点します \u2014 最速の "
            "総レースタイムが勝利します。\n\n"
            "流れ:\n\n"
            "> **スペック** \u2014 構造化されたPRDプロセスで製品を定義します。\n"
            ">\n"
            "> **ビルド** \u2014 レースエンジニアがテスト駆動開発で構築します。\n"
            ">\n"
            "> **レース** \u2014 製品が24グランプリを実行します。最高チャンピオンシップスコアが勝利します。\n\n"
            "準備ができたら**スペック収集開始**をクリックしてください。"
        ),
        "zh": (
            "欢迎来到AI创新大奖赛，{team_name}队！\n\n"
            "你们是一支争夺大奖赛AI策略合同的创业团队。你们的使命："
            "设计并构建一个AI赛事策略师，决定何时进站以及装配哪种轮胎。"
            "模拟器会对每个产品评分\u2014\u2014总比赛时间最快者获胜。\n\n"
            "流程如下：\n\n"
            "> **规格定义** \u2014 通过结构化的PRD流程定义你的产品。\n"
            ">\n"
            "> **构建** \u2014 赛事工程师使用测试驱动开发进行构建。\n"
            ">\n"
            "> **比赛** \u2014 你的产品参加24场大奖赛。最高锦标赛积分获胜。\n\n"
            "准备好后点击**开始规格收集**。"
        ),
    },

    # -- build briefing (lock_prd + message_process) --
    "build_briefing": {
        "en": (
            "PRD signed off. Here's what happens next.\n\n"
            "Our Race Engineer builds your AI Race Strategist using a "
            "**Test-Driven Development** approach \u2014 the same methodology proven "
            "successful with AI-powered development:\n\n"
            "1. **Read the spec** \u2014 Parse your PRD into concrete implementation rules\n"
            "2. **Write tests first** \u2014 Create validation tests from your requirements "
            "and the Release Criteria before writing any strategy code\n"
            "3. **Build the strategy** \u2014 Implement `generate_strategy()` to pass all tests\n"
            "4. **Run the simulator** \u2014 Execute all 24 championship race scenarios\n"
            "5. **Score and publish** \u2014 Results auto-publish to the leaderboard\n\n"
            "Building now..."
        ),
        "ko": (
            "PRD 승인 완료. 다음 단계입니다.\n\n"
            "레이스 엔지니어가 **테스트 주도 개발(TDD)** 방식으로 AI 레이스 전략가를 "
            "구축합니다 \u2014 AI 기반 개발에서 검증된 방법론입니다:\n\n"
            "1. **스펙 분석** \u2014 PRD를 구체적인 구현 규칙으로 변환\n"
            "2. **테스트 먼저 작성** \u2014 요구사항과 릴리스 기준에서 검증 테스트 생성\n"
            "3. **전략 구축** \u2014 모든 테스트를 통과하도록 `generate_strategy()` 구현\n"
            "4. **시뮬레이터 실행** \u2014 24개 챔피언십 레이스 시나리오 전체 실행\n"
            "5. **채점 및 발행** \u2014 결과가 리더보드에 자동 반영\n\n"
            "빌드를 시작합니다..."
        ),
        "ja": (
            "PRD承認完了。次のステップです。\n\n"
            "レースエンジニアが**テスト駆動開発（TDD）**アプローチで "
            "AIレースストラテジストを構築します \u2014 AI開発で実証済みの方法論です:\n\n"
            "1. **スペック読み取り** \u2014 PRDを具体的な実装ルールに変換\n"
            "2. **テスト先行作成** \u2014 要件とリリース基準から検証テストを作成\n"
            "3. **戦略構築** \u2014 全テストをパスする`generate_strategy()`を実装\n"
            "4. **シミュレーター実行** \u2014 24チャンピオンシップレースシナリオを実行\n"
            "5. **採点・公開** \u2014 結果がリーダーボードに自動反映\n\n"
            "ビルドを開始します..."
        ),
        "zh": (
            "PRD已签署。接下来的步骤如下。\n\n"
            "赛事工程师将使用**测试驱动开发（TDD）**方法构建你的AI赛事策略师"
            "\u2014\u2014这是AI驱动开发中经过验证的方法论：\n\n"
            "1. **读取规格** \u2014 将PRD解析为具体的实现规则\n"
            "2. **先写测试** \u2014 根据需求和发布标准创建验证测试\n"
            "3. **构建策略** \u2014 实现`generate_strategy()`使所有测试通过\n"
            "4. **运行模拟器** \u2014 执行全部24场锦标赛场景\n"
            "5. **评分并发布** \u2014 结果自动发布到排行榜\n\n"
            "正在构建..."
        ),
    },

    # -- error messages --
    "team_not_found": {
        "en": "Team '{team_id}' not found",
        "ko": "팀 '{team_id}'을(를) 찾을 수 없습니다",
        "ja": "チーム '{team_id}' が見つかりません",
        "zh": "未找到队伍 '{team_id}'",
    },
    "team_id_required": {
        "en": "team_id required",
        "ko": "team_id가 필요합니다",
        "ja": "team_idが必要です",
        "zh": "需要提供team_id",
    },
    "empty_message": {
        "en": "Empty message",
        "ko": "빈 메시지입니다",
        "ja": "メッセージが空です",
        "zh": "消息为空",
    },
    "message_too_long": {
        "en": "Message too long (max 10000 chars)",
        "ko": "메시지가 너무 깁니다 (최대 10000자)",
        "ja": "メッセージが長すぎます（最大10000文字）",
        "zh": "消息过长（最多10000字符）",
    },
    "not_joined": {
        "en": "Not joined to a team. Send 'join' first.",
        "ko": "팀에 참가하지 않았습니다. 먼저 'join'을 보내세요.",
        "ja": "チームに参加していません。まず 'join' を送信してください。",
        "zh": "尚未加入队伍。请先发送 'join'。",
    },
    "no_floor": {
        "en": "You don't hold the floor. Raise your hand first.",
        "ko": "발언권이 없습니다. 먼저 발언권을 요청하세요.",
        "ja": "発言権がありません。まず挙手してください。",
        "zh": "你没有发言权。请先举手。",
    },
    "guardrail_blocked": {
        "en": "Message blocked by content policy.",
        "ko": "콘텐츠 정책에 의해 메시지가 차단되었습니다.",
        "ja": "コンテンツポリシーによりメッセージがブロックされました。",
        "zh": "消息被内容策略拦截。",
    },
    "guardrail_unavailable": {
        "en": "Content check temporarily unavailable. Please try again.",
        "ko": "콘텐츠 확인이 일시적으로 불가합니다. 다시 시도해 주세요.",
        "ja": "コンテンツチェックが一時的に利用できません。もう一度お試しください。",
        "zh": "内容检查暂时不可用。请重试。",
    },
    "game_locked": {
        "en": "Game is locked \u2014 new joins are disabled",
        "ko": "게임이 잠겼습니다 \u2014 새로운 참가가 비활성화되었습니다",
        "ja": "ゲームがロックされています \u2014 新規参加は無効です",
        "zh": "游戏已锁定\u2014\u2014禁止新玩家加入",
    },
    "nickname_required": {
        "en": "team_id and nickname required",
        "ko": "team_id와 닉네임이 필요합니다",
        "ja": "team_idとニックネームが必要です",
        "zh": "需要提供team_id和昵称",
    },
    "nickname_too_long": {
        "en": "Nickname too long (max 30 chars)",
        "ko": "닉네임이 너무 깁니다 (최대 30자)",
        "ja": "ニックネームが長すぎます（最大30文字）",
        "zh": "昵称过长（最多30个字符）",
    },
    "prd_must_lock": {
        "en": "PRD must be locked before generating",
        "ko": "생성 전에 PRD를 잠가야 합니다",
        "ja": "生成前にPRDをロックする必要があります",
        "zh": "生成前必须锁定PRD",
    },
    "budget_exhausted": {
        "en": "Token budget exhausted",
        "ko": "토큰 예산이 소진되었습니다",
        "ja": "トークン予算を使い切りました",
        "zh": "Token预算已耗尽",
    },
    "build_already_creating": {
        "en": "Build already being created \u2014 please wait",
        "ko": "빌드가 이미 생성 중입니다 \u2014 잠시 기다려 주세요",
        "ja": "ビルドは既に作成中です \u2014 お待ちください",
        "zh": "构建正在创建中\u2014\u2014请稍候",
    },
    "build_already_running": {
        "en": "A build is already running",
        "ko": "빌드가 이미 실행 중입니다",
        "ja": "ビルドが既に実行中です",
        "zh": "构建已在运行中",
    },
    "agent_error": {
        "en": "Team Principal encountered an error. Please try again.",
        "ko": "팀 프린시펄에서 오류가 발생했습니다. 다시 시도해 주세요.",
        "ja": "チームプリンシパルでエラーが発生しました。もう一度お試しください。",
        "zh": "Team Principal遇到错误。请重试。",
    },
    "no_prd_found": {
        "en": "No PRD found. Complete the Design phase first \u2014 the Design Lead must save and sign off the PRD.",
        "ko": "PRD를 찾을 수 없습니다. 먼저 설계 단계를 완료하세요 \u2014 설계 리드가 PRD를 저장하고 승인해야 합니다.",
        "ja": "PRDが見つかりません。まず設計フェーズを完了してください \u2014 デザインリードがPRDを保存・承認する必要があります。",
        "zh": "未找到PRD。请先完成设计阶段\u2014\u2014设计负责人必须保存并签署PRD。",
    },
    "no_prd_build": {
        "en": "No PRD found. Complete the spec phase and sign off the PRD before building.",
        "ko": "PRD를 찾을 수 없습니다. 빌드 전에 스펙 단계를 완료하고 PRD를 승인하세요.",
        "ja": "PRDが見つかりません。ビルド前にスペックフェーズを完了し、PRDを承認してください。",
        "zh": "未找到PRD。请在构建前完成规格阶段并签署PRD。",
    },
    "not_enough_spec": {
        "en": "I couldn't find enough specification content to build a PRD. Please complete the design phase first.",
        "ko": "PRD를 작성할 만큼 충분한 스펙 내용을 찾지 못했습니다. 먼저 설계 단계를 완료하세요.",
        "ja": "PRDを作成するのに十分なスペック内容が見つかりませんでした。まず設計フェーズを完了してください。",
        "zh": "没有找到足够的规格内容来构建PRD。请先完成设计阶段。",
    },
    "build_complete_fallback": {
        "en": "Build complete",
        "ko": "빌드 완료",
        "ja": "ビルド完了",
        "zh": "构建完成",
    },
}


def t(key: str, locale: str = "en", **kwargs: str) -> str:
    """Look up a translated string. Falls back to English."""
    entry = _STRINGS.get(key, {})
    template = entry.get(locale) or entry.get("en", key)
    if kwargs:
        return template.format(**kwargs)
    return template
