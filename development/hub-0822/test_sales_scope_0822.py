"""Regression of user job #164: a sales-only attribution prohibition is not an
Avito/Direct data-read request. Uses isolated SQLite and mock broker only.
"""
from __future__ import annotations
import unittest
from copy import deepcopy
from unittest.mock import patch

import agent_contracts as c
import unified_agent as agent
from test_management_host import ManagementHostTests

SALES_164 = """**Управленческое задание: Аналитика продаж и CRM — повышение конверсии обращений в оплаченные заказы**
Проведи самостоятельный управленческий анализ продаж FELICE с использованием доступных сохранённых данных CRM, Аналитики продаж и FELICE FINANCE.
Цель: определить, где компания теряет потенциальных клиентов и прибыль, и предложить действия для увеличения количества оплаченных заказов.
Основные периоды сравнения: 9–22 ноября 2026 года; 23 ноября – 6 декабря 2026 года.
Для финансовых движений учитывай установленный рабочий день 06:00–06:00.
Выполни самостоятельно:
1. Проанализируй сохранённые обращения, лиды и их источники. Отделяй подтверждённых клиентов от нецелевых обращений, неподтверждённых лидов и дублей.
2. Проверь обработку обращений менеджерами: скорость первого ответа, отсутствие ответов, последующие действия, обещания клиентам и возможные потерянные продажи.
3. Проанализируй движение по воронке: обращение → квалификация → коммерческое предложение → заказ → оплата.
4. Определи количество и суммы оплаченных заказов по подтверждённым движениям ДДС. Заказы без оплат не включай в оплаченные продажи; частично оплаченные и возвраты показывай отдельно.
5. Проверь доступную себестоимость и маржу. Если себестоимость недостоверна или отсутствует, не рассчитывай вымышленную прибыль.
6. Определи, какие товары и бизнес-направления имеют подтверждённые результаты, а по каким аналитика недостаточна.
7. Проверь, какие источники обращений можно достоверно связать с заказами и оплатами. Не присваивай продажам источник Авито или Директ по предположению.
8. Используй ранее утверждённые правила, обратную связь менеджеров и результаты предыдущих управленческих решений, если они доступны и относятся к исследуемой области.
Подготовь управленческий результат:
- Состояние продаж и изменение результатов между периодами.
- Основные подтверждённые причины потерь клиентов или возможные точки улучшения.
- Оценка работы менеджеров по проверяемым показателям.
- До трёх приоритетных решений для увеличения оплаченных заказов и улучшения маржинальности.
Разделяй подтверждённые факты, гипотезы и отсутствующие сведения.
Ограничения: только чтение сохранённых данных. Не изменяй CRM, статусы заказов, оплаты, финансовые движения или данные клиентов.
Не создавай и не подтверждай лиды и задачи. Не отправляй сообщения.
Начни с управленческого вывода: как работают продажи сейчас, где находятся основные потери и какие решения руководителя наиболее важны."""

class Sales164SourceContractTests(unittest.TestCase):
    def setUp(self):
        self.fixture = ManagementHostTests('test_real_dispatcher_host_engine_reads_and_saves_provable_analysis')
        self.fixture.setUp()
        p1=patch.object(agent, '_detect_manufacturer', return_value='')
        p2=patch.object(agent, '_detect_employee', return_value=None)
        self.addCleanup(p1.stop)
        self.addCleanup(p2.stop)
        p1.start()
        p2.start()
        self.addCleanup(self.close_fixture)

    def close_fixture(self):
        self.fixture.tearDown()
        self.fixture.doCleanups()

    def parse(self):
        return self.fixture.interpret_standalone(SALES_164)

    def test_exact_negated_source_terms_not_required(self):
        self.assertEqual(c.explicit_sources(SALES_164), [])
        u = self.parse()
        self.assertEqual(u['skill'], 'sales')
        self.assertEqual(u['sources'], ['sales'])
        self.assertEqual(u['task_contract']['sources'], [])
        self.assertFalse(u['needs_clarification'])

    def test_sales_real_handler_does_not_raise_caseaccesserror(self):
        u = self.parse()
        u['current_job_id'] = 164
        answer, meta = agent.answer_request_with_meta(self.fixture.con, SALES_164, u)
        self.assertEqual(meta['handler'], 'management_execution')
        self.assertEqual(meta['source'], 'sales')
        self.assertFalse(meta['new_api_requests'])
        self.assertFalse(meta['external_write_performed'])
        outcome=c.evaluate_contract(u['task_contract'],u,answer,meta)
        self.assertNotIn('requested_source_avito', outcome['violations'])
        self.assertNotIn('requested_source_yandex_direct', outcome['violations'])

    def test_saved_v130_contract_case164_can_be_reprocessed_without_mutation(self):
        u = self.parse()
        legacy = deepcopy(u['task_contract'])
        legacy['contract_version'] = '1.3.0'
        legacy['sources'] = ['avito', 'yandex_direct']
        legacy['sha256'] = c.contract_digest(legacy)
        saved = deepcopy(legacy)
        u['task_contract'] = legacy
        u['current_job_id'] = 164
        answer, meta = agent.answer_request_with_meta(self.fixture.con, SALES_164, u)
        outcome = c.evaluate_contract(legacy,u,answer,meta)
        self.assertEqual(legacy,saved)
        self.assertNotIn('requested_source_avito',outcome['violations'])
        self.assertNotIn('requested_source_yandex_direct',outcome['violations'])

    def test_positive_cross_source_sales_question_requires_real_reads(self):
        s='Продажи CRM. Сопоставь подтверждённые лиды Авито и Директа с заказами. Подготовь предложения.'
        contract=c.build_contract(s,{'skill':'sales'})
        self.assertEqual(contract['sources'], ['avito','yandex_direct'])
        out=c.evaluate_contract(contract,{'skill':'sales','original_task_text':s},'нет данных',{'source':'sales'})
        self.assertIn('requested_source_avito',out['violations'])
        self.assertIn('requested_source_yandex_direct',out['violations'])

    def test_old_positive_cross_source_contract_still_restricted(self):
        s='Продажи CRM. Сопоставь подтверждённые лиды Авито и Директ с заказами. Не присваивай сделки без проверки.'
        contract=c.build_contract(s,{'skill':'sales'})
        contract['contract_version']='1.3.0'
        contract['sha256']=c.contract_digest(contract)
        out=c.evaluate_contract(contract,{'skill':'sales','original_task_text':s},'нет данных',{'source':'sales'})
        self.assertIn('requested_source_avito',out['violations'])
        self.assertIn('requested_source_yandex_direct',out['violations'])

    def test_tampered_legacy_original_does_not_weaken_scope(self):
        text='Продажи CRM. Не присваивай продажам источник Авито или Директ по предположению.'
        contract=c.build_contract(text,{'skill':'sales'})
        contract['sources']=['avito','yandex_direct']
        contract['contract_version']='1.3.0'
        contract['sha256']=c.contract_digest(contract)
        u={'skill':'sales','original_task_text':text+' Неавторизованное изменение.'}
        out=c.evaluate_contract(contract,u,'нет данных',{'source':'sales'})
        self.assertIn('original_task_text_preserved',out['violations'])
        self.assertIn('requested_source_avito',out['violations'])

    def test_positive_source_after_prohibition_stays_required(self):
        text='Не присваивай расходы Директу без основания. Проверь Авито по подтверждённым обращениям.'
        self.assertEqual(c.explicit_sources(text),['avito'])
        text2='Продажи CRM. Проверь затраты Яндекс Директа. Не присваивай заявки Авито без доказательства.'
        self.assertEqual(c.explicit_sources(text2),['yandex_direct'])

    def test_no_sales_permission_still_denies_execution(self):
        self.fixture.actor['allowed_sources']=['avito','yandex_direct']
        from agent_tool_adapters import ToolAccessError
        with self.assertRaises(ToolAccessError):
            self.parse()

if __name__=='__main__':
    unittest.main()
