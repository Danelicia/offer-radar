from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from bot.config import now_br

SUBNICHE_PIVOT_MAP: list[tuple[tuple[str, ...], str, str]] = [
    (
        ("nr", "brigada", "cipa", "segurança do trabalho", "socorros", "bombeiro", "treinamento corporativo", "treinamentos corporativos"),
        "Capacitação Técnica, NRs & Treinamentos",
        "Subnichos 4º–6º: (4º) Dinâmicas Presenciais NR-35 / Trabalho em Altura; (5º) Kit Treinamento Prático NR-10 / Segurança Elétrica; (6º) Simulações Práticas CIPA & Primeiros Socorros.",
    ),
    (
        ("dinâmica", "dinamica", "slide", "aula", "professor", "pedag", "bncc", "escolar", "história", "biologia", "geografia", "inglês"),
        "Educação & Materiais Prontos p/ Professores",
        "Subnichos 4º–6º (evitar Alfabetização/Matemática/Inglês): (4º) Slides + Experimentos de Química/Física Ensino Médio; (5º) Debates e Atualidades Filosofia/Sociologia ENEM; (6º) Dinâmicas Práticas de Educação Física BNCC.",
    ),
    (
        ("receita", "conserva", "confeitaria", "bolo", "massa", "pão", "airfryer", "marmita", "culinária", "batida", "licor", "gourmet"),
        "Gastronomia Prática & Renda Extra",
        "Subnichos 4º–6º (evitar Bolos/Doces/Marmita Fit): (4º) Antepastos, Caponatas e Pastas Gourmet em Pote; (5º) Temperos Caseiros, Sais Defumados & Molhos Artesanais; (6º) Drinks Zero Álcool / Sodas Italianas p/ Eventos.",
    ),
    (
        ("crochê", "amigurumi", "bordado", "artesanato", "molde", "sabonete", "vela", "costura", "festa", "papelaria"),
        "Artesanato, DIY & Papelaria",
        "Subnichos 4º–6º: (4º) Quilling / Bordado e Filigrana em Papel; (5º) Etiquetas Escolares Editáveis Volta às Aulas; (6º) Tags e Embalagens Imprimíveis p/ Saboaria e Confeiteiras.",
    ),
    (
        ("3d", "stl", "cnc", "laser", "mdf", "marcenaria", "pedreiro", "orçamento", "churrasqueira", "eletricista"),
        "Maker, Projetos Técnicos & Autônomos",
        "Subnichos 4º–6º: (4º) Vetores Prontos p/ Corte Laser MDF/Acrílico c/ Licença Comercial; (5º) Gabaritos e Projetos Router CNC Marcenaria; (6º) Tabela de Preço por m² + Orçamento PDF p/ Eletricistas e Pintores.",
    ),
    (
        ("bíblico", "biblico", "pregação", "devocional", "célula", "catequese", "igreja", "litúrgica"),
        "Religião, Ministério & Estudos Bíblicos",
        "Subnichos 4º–6º: (4º) Dinâmicas Quebra-Gelo p/ Células de Jovens e Casais; (5º) Atividades Visuais Imprimíveis p/ Catequese/EBD; (6º) Mapas Mentais Cronológicos dos Livros Bíblicos.",
    ),
]


def infer_niche_and_pivots(text_blob: str, fallback_family: str = "Infoproduto Low Ticket") -> tuple[str, str]:
    low = (text_blob or "").lower()
    for triggers, niche_label, pivots in SUBNICHE_PIVOT_MAP:
        for t in triggers:
            # termos curtos ("nr", "cipa", "3d", "cnc"...) só valem como palavra inteira; evita "nr" dentro de outra palavra
            hit = bool(re.search(rf"\b{re.escape(t)}\b", low)) if len(t) <= 4 else (t in low)
            if hit:
                return niche_label, pivots
    return (
        fallback_family,
        "Aplicar Regra Guilherme (Vídeo 2): mapear 10 subnichos irmãos -> filtrar os 6 de maior busca no Brasil -> descartar Top 1–3 (leilão caro) e lançar do 4º ao 6º subnicho com novo ângulo.",
    )


def score_and_classify_offer(
    data: dict[str, Any],
    prev_snapshots_dates: set[int],
    first_ads_count: int | None,
    prev_ads_count: int | None,
    is_night_window: bool,
) -> tuple[int, dict[str, Any], str, str]:
    """
    Pontuação 0-100 e classificação nas 7 categorias fiéis à metodologia Guilherme Ferreira.
    """
    has_expert = bool(data.get("has_real_expert_face", False))
    funnel_type = (data.get("funnel_type") or "landing_page").lower()
    price_front = data.get("price_front")
    active_ads = int(data.get("active_ads_count") or 0)
    days_running = int(data.get("days_running") or 0)
    competitors = data.get("competitors") or []

    discard_reasons: list[str] = []
    if has_expert:
        discard_reasons.append("Expert/rosto real com autoridade consolidada (Vídeos 3, 5 e 6).")
    if funnel_type in ("whatsapp", "quiz", "ecommerce", "physical", "no_landing"):
        discard_reasons.append(f"Funil '{funnel_type}' descartado na metodologia (foco 100% em Landing Page direta — Vídeos 5 e 6).")
    if price_front is not None and float(price_front) > 97.0:
        discard_reasons.append(f"Ticket front R$ {float(price_front):.2f} acima do teto Low Ticket R$ 97 (Vídeo 6).")
    if prev_ads_count is not None and active_ads == 0 and not is_night_window:
        discard_reasons.append("Anúncios zerados fora da janela noturna.")

    if discard_reasons:
        return (
            0,
            {
                "A_volume_anuncios": 0,
                "B_tempo_veiculacao": 0,
                "C_evolucao_e_criativos": 0,
                "D_pagina_ticket_checkout": 0,
                "E_concorrencia_pivotagem": 0,
                "F_facilidade_producao": 0,
                "eliminated": True,
            },
            "Descartada",
            " | ".join(discard_reasons),
        )

    # Pilar A: Volume de anúncios na página (0 a 25) — Zona Ouro 15-40 (Vídeo 5)
    if 15 <= active_ads <= 40:
        s_ads = 25
    elif 10 <= active_ads <= 14:
        s_ads = 18
    elif 41 <= active_ads <= 79:
        # Passou da zona ouro porque está crescendo: não perde pontos por escalar.
        s_ads = 25 if first_ads_count is not None and active_ads > first_ads_count else 15
    elif 3 <= active_ads <= 9:
        s_ads = 10
    elif active_ads >= 80:
        s_ads = 5
    elif active_ads >= 1:
        s_ads = 2
    else:
        s_ads = 0

    # Verificar renovação recente de criativos (últimos 14 dias — padrão Vídeo 2)
    newest_age_days = None
    newest_str = data.get("newest_ad_start_date")
    if newest_str:
        try:
            dt_new = datetime.strptime(str(newest_str)[:10], "%Y-%m-%d").date()
            newest_age_days = max(0, (now_br().date() - dt_new).days)
        except Exception:
            newest_age_days = None
    has_recent_renewal = newest_age_days is not None and newest_age_days <= 14

    # Pilar B: Tempo de veiculação / Ciclo 60-90d (0 a 20)
    if 10 <= days_running <= 30:
        s_days = 20
    elif 7 <= days_running <= 9:
        s_days = 16
    elif 31 <= days_running <= 59:
        s_days = 12
    elif 3 <= days_running <= 6:
        s_days = 8
    elif 0 <= days_running < 3:
        s_days = 3
    elif 60 <= days_running < 90 and has_recent_renewal:
        s_days = 8
    else:
        s_days = 0

    # Pilar C: Consistência multi-dia (3-5 dias) & Mix Andromeda Vídeo+Imagem (0 a 20)
    # prev_snapshots_dates = índices dos períodos de 24h observados (0 = primeiras 24h).
    # days_observed 4 = 72h completas; só aí a oferta conta como 3 dias monitorados.
    days_observed = max(prev_snapshots_dates, default=0) + 1
    v_ads = int(data.get("video_ads_count") or 0)
    i_ads = int(data.get("image_ads_count") or 0)
    has_mix = (v_ads > 0 and i_ads > 0) or (v_ads >= 3)

    if days_observed <= 1:
        s_evol = min(8, (6 if days_running >= 7 else 4) + (2 if has_mix else 0))
    else:
        net_first = active_ads - (first_ads_count if first_ads_count is not None else active_ads)
        net_prev = active_ads - (prev_ads_count if prev_ads_count is not None else active_ads)
        if net_prev < -5 and not is_night_window and active_ads < 10:
            s_evol = 3
        elif days_observed >= 4:
            if active_ads >= 10 and net_first >= -2:
                s_evol = 18 + (2 if has_mix else 0)
            elif net_first > 0:
                s_evol = 16 + (2 if has_mix else 0)
            else:
                s_evol = 11
        else:
            if active_ads >= 10 and net_first >= 0:
                s_evol = 13 + (2 if has_mix else 0)
            else:
                s_evol = 10 + (1 if has_mix else 0)
        s_evol = min(20, max(0, s_evol))

    # Pilar D: Estrutura comercial, Página & Ticket (0 a 15)
    pf = float(price_front) if price_front is not None else None
    pp = float(data["price_premium"]) if data.get("price_premium") is not None else None
    two_plans = bool(data.get("has_two_plans")) or (pf is not None and pp is not None and pp > pf)
    if pf is not None:
        if 7.0 <= pf <= 15.90 and two_plans and pp is not None and 13.90 <= pp <= 39.90:
            s_ticket = 5
        elif 3.5 <= pf <= 37.90:
            s_ticket = 4
        elif pf <= 67.0:
            s_ticket = 3
        else:
            s_ticket = 2
    else:
        s_ticket = 2

    s_vis = 4 if (data.get("has_mockup") or data.get("has_vsl")) else 2
    s_proof = (2 if data.get("has_testimonials") else 0) + (2 if data.get("has_visual_bonuses") else 0)
    s_chk = 2 if (data.get("checkout_platform") and data.get("checkout_platform") != "desconhecido") else 1
    s_page = min(15, s_ticket + s_vis + s_proof + s_chk)

    # Pilar E: Concorrência & Espaço 4º-6º Subnicho (0 a 10)
    comp_count = len(competitors) if isinstance(competitors, list) else 0
    s_comp = 9 if comp_count == 0 else (7 if comp_count <= 2 else 4)

    # Pilar F: Facilidade de Produção Sem Rosto (0 a 10)
    s_prod = 9 if (pf is None or pf <= 29.90) else 7

    total = s_ads + s_days + s_evol + s_page + s_comp + s_prod
    breakdown = {
        "A_volume_anuncios": s_ads,
        "B_tempo_veiculacao": s_days,
        "C_evolucao_e_criativos": s_evol,
        "D_pagina_ticket_checkout": s_page,
        "E_concorrencia_pivotagem": s_comp,
        "F_facilidade_producao": s_prod,
        "days_observed": days_observed,
    }

    # Saturação
    sat_reasons: list[str] = []
    if days_running >= 90:
        sat_reasons.append(f"Rodando há {days_running} dias (>=90d — Guilherme não pega oferta com mais de 60–90 dias; usar só p/ pivotar subnichos 4º–6º).")
    elif days_running >= 60 and not has_recent_renewal:
        sat_reasons.append(f"Rodando há {days_running} dias sem criativos novos nos últimos 14 dias.")
    if active_ads >= 85:
        sat_reasons.append(f"Leilão dominado por player com {active_ads} anúncios ativos (Vídeo 5).")

    if sat_reasons:
        return total, breakdown, "Saturada", " | ".join(sat_reasons)

    # Regra estrita: só sobe para 'Com indícios de escala' ou 'Recomendada para teste' APÓS cumprir 3 a 5 dias de monitoramento real no Radar!
    if days_observed >= 4:
        if total >= 82 and active_ads >= 12 and 7 <= days_running < 90:
            cat = "Recomendada para teste"
        elif total >= 74 and active_ads >= 10 and days_running >= 7:
            cat = "Com indícios de escala"
        elif total >= 65 and active_ads >= 6:
            cat = "Promissora"
        else:
            cat = "Em monitoramento"
    else:
        # Dias 1 e 2: permanece em observação (nunca vai para #ofertas-validadas antes do 3º dia)
        if total >= 65 and active_ads >= 6:
            cat = "Promissora"
        elif days_observed >= 2:
            cat = "Em monitoramento"
        else:
            cat = "Descoberta recente"

    return total, breakdown, cat, ""
