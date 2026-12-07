"""Regression: tasks #2 Direct/Metrica and #3 Sales must not ask for Avito account."""
from __future__ import annotations

import unittest
from unittest.mock import patch

import agent_contracts
import agent_tool_adapters as adapters
import unified_agent as agent
from test_management_host import ManagementHostTests

DIRECT_PROMPT = """**Управленческое задание: Яндекс Директ и Метрика — увеличение заявок на кухни**
Проведи самостоятельный управленческий анализ рекламы Яндекс Директ, связанной с сайтом https://kitchen.felice.ru.
Используй только однозначно установленный рекламный аккаунт и соответствующий счётчик Метрики.
Сравни периоды: 9–22 ноября 2026 года; 23 ноября – 6 декабря 2026 года.
Проверь расходы, показы, клики, CTR, стоимость клика и доступные конверсии кампаний.
Проанализируй поисковые запросы, ключевые фразы, минус-фразы, параметры объявлений и нецелевые обращения.
Подготовь до трёх приоритетных предложений и критерии проверки.
Если данных недостаточно, укажи точный пробел.
Ограничения: только сохранённые данные. Не изменяй кампании, стратегию, ставки, бюджет, минус-фразы, цели Метрики или сайт. Не запускай экспериментов.
Ответ начни с краткой оценки рекламы."""

SALES_PROMPT = """**Управленческое задание: Аналитика продаж и CRM — повышение конверсии обращений в оплаченные заказы**
Проведи самостоятельный управленческий анализ продаж FELICE с использованием сохранённых данных CRM, Аналитики продаж и FELICE FINANCE.
Основные периоды сравнения: 9–22 ноября 2026 года; 23 ноября – 6 декабря 2026 года.
Проанализируй обращения, лиды и их источники, работу менеджеров, скорость ответа, заказы и подтверждённые оплаты ДДС.
Проверь достоверность данных, себестоимость и маржу. Проанализируй причины потерь клиентов и прибыли.
Проверь, какие источники обращений можно достоверно связать с заказами и оплатами. Не присваивай продажам источник Авито или Директ по предположению.
Подготовь до трёх приоритетных решений и способы проверки.
Ограничения: только сохранённые данные. Не изменяй CRM, статусы заказов, оплаты. Не создавай и не подтверждай лиды и задачи. Не отправляй сообщения."""

class IndependentDomainRouting0821(unittest.TestCase):
    def setUp(self):
        self.host = ManagementHostTests('test_direct_standalone_catalog_selects_exact_authorized_name_before_real_execution')
        self.host.setUp()
        self.host.direct_catalog()
        p1=patch.object(agent,'_detect_manufacturer',return_value='')
        p2=patch.object(agent,'_detect_employee',return_value=None)
        self.addCleanup(p1.stop)
        self.addCleanup(p2.stop)
        p1.start()
        p2.start()
        self.addCleanup(self.cleanup_host)

    def cleanup_host(self):
        self.host.tearDown()
        self.host.doCleanups()

    def test_direct_metrica_is_not_avito(self):
        u=self.host.interpret_standalone(DIRECT_PROMPT)
        self.assertEqual(u['skill'],'direct')
        self.assertEqual(u['platform'],'yandex_direct')
        self.assertEqual(set(u['sources']),{'yandex_direct','yandex_metrica'})
        self.assertEqual(u['routing_trace']['explicit_primary_task_domain'],'direct')
        self.assertFalse(u['needs_clarification'])
        self.assertNotIn('Уточните аккаунт Авито',u.get('clarification') or '')
        self.assertEqual(u['account_external_id'],'account-A')
        self.assertFalse(u.get('explicit_real_analytics'))
        self.assertFalse(u['request_contract']['quality_check_requested'])
        self.assertFalse(u['execution_policy']['external_writes_allowed'])

    def test_sales_with_incidental_avito_direct_is_not_avito(self):
        u=self.host.interpret_standalone(SALES_PROMPT)
        self.assertEqual(u['skill'],'sales')
        self.assertEqual(u['intent'],'action_recommendation')
        self.assertEqual(u['sources'],['sales'])
        self.assertEqual(u['routing_trace']['explicit_primary_task_domain'],'sales')
        self.assertFalse(u['needs_clarification'])
        self.assertEqual(u.get('account_external_id'),'')
        self.assertNotIn('Уточните аккаунт Авито',u.get('clarification') or '')
        self.assertFalse(u['request_contract']['quality_check_requested'])
        self.assertFalse(u['request_contract']['explicit_real_analytics'])
        self.assertFalse(u['execution_policy']['external_writes_allowed'])

    def test_short_independent_sales_and_direct_without_heading(self):
        for text, expected in (
            ('Проведи самостоятельный управленческий анализ продаж CRM. '
             'Проверь полноту статистики. Не присваивай источник Авито и Директ.', 'sales'),
            ('Проведи самостоятельный управленческий анализ рекламы Яндекс Директ. '
             'Проанализируй объявления и обращения.', 'direct'),
        ):
            hint=agent._intent_first(agent._clean_question(agent_contracts.positive_request(text)),text)
            self.assertEqual(hint['skill'],expected, text)
            self.assertEqual(agent._explicit_current_task_domain(text),expected)

    def test_other_sources_in_body_cannot_override_title(self):
        text='**Управленческое задание: Аналитика продаж и CRM**\nНе присваивай лиды Авито или Директ без связки. Проверь полноту данных и причины потери продаж.'
        self.assertEqual(agent._explicit_current_task_domain(text),'sales')
        hint=agent._intent_first(agent._clean_question(text),text)
        self.assertEqual(hint['skill'],'sales')
        c=agent._explicit_question_requirements(text,agent._clean_question(text))
        self.assertFalse(c['explicit_real_analytics'])
        self.assertFalse(c['quality_check_requested'])
        self.assertEqual(c['source'],'')

    def test_avito_task_and_genuine_cross_source_remain_unchanged(self):
        avito='Авито, «Фабрика мебели». Проверь полноту данных, просмотры и расходы за 5–18 ноября 2026 года.'
        hint=agent._intent_first(agent._clean_question(avito),avito)
        self.assertEqual(hint['skill'],'avito')
        self.assertNotEqual(agent._explicit_current_task_domain(avito),'sales')
        cross='**Управленческое задание: Авито и Яндекс Директ — сравнить маркетинг**\nНайди главную проблему и предложи решение.'
        self.assertEqual(agent._explicit_current_task_domain(cross),'')
        self.assertEqual(agent._intent_first(agent._clean_question(cross),cross)['skill'],'marketing_cross')

    def test_sales_authorization_is_not_bypassed_by_source_words(self):
        self.host.actor['allowed_sources']=['avito','yandex_direct','yandex_metrica']
        with self.assertRaises(adapters.ToolAccessError):
            self.host.interpret_standalone(SALES_PROMPT)

if __name__=='__main__':
    unittest.main()
