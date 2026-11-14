"""Exercise every onboarding API in order against one company."""
import asyncio, json, sys
from unittest.mock import AsyncMock, patch
sys.path.insert(0, '.')
from sqlalchemy import text
from app.core.db import Session
from app.models.entities import User, Company, Product, ExtractionJob
from app.models.intelligence import IntelligenceLink
from tests.fixtures.crawler_profile import CLAY_PROFILE

STEP = 0
def step(name, detail=''):
    global STEP; STEP += 1
    print(f'\n{STEP:2}. {name}')
    if detail: print(f'    {detail}')

def crawler(path, *a, **k):
    if '/business-profile' in path: return CLAY_PROFILE
    if path.endswith('/live') or '/live?' in path: return {'pages': [], 'status': 'COMPLETED'}
    if '/questions' in path: return {'questions': [], 'ready': True}
    if '/crawls/' in path: return {'crawl_id': 39, 'status': 'COMPLETED', 'stage': 'done'}
    return {}

async def main():
    async def fake_req(method, path, payload=None): return crawler(path)
    async with Session() as db:
        await db.execute(text("DELETE FROM users WHERE email='runall@example.com'"))
        await db.commit()

    async with Session() as db:
        u = User(email='runall@example.com', name='Run All', password_hash='x')
        db.add(u); await db.flush(); uid = u.id
        await db.commit()

    from app.routers import companies as R_co, products as R_pr, onboarding as R_on, \
                            intelligence as R_in, projects as R_pj
    from app.schemas.api import CreateCompany, CompanyPatch, ProductCreate, ProductPatch, VerifyProduct

    with patch('app.services.intelligence.client.crawler_request', new=AsyncMock(side_effect=fake_req)), \
         patch('app.routers.onboarding.crawler_request', new=AsyncMock(side_effect=fake_req)), \
         patch('app.routers.intelligence.crawler_request', new=AsyncMock(side_effect=fake_req)), \
         patch('app.services.intelligence.sync.crawler_request', new=AsyncMock(side_effect=fake_req)), \
         patch('app.routers.products.crawler_request', new=AsyncMock(side_effect=fake_req)):

        async with Session() as db:
            user = await db.get(User, uid)
            step('POST /companies', 'create')
            r = await R_co.create_company(CreateCompany(name='Clay', website_url='https://www.clay.com/'), db, user)
            cid = r['data']['company']['id']; print(f'    -> company_id={cid} status={r["data"]["company"]["status"]}')

        async with Session() as db:
            user = await db.get(User, uid)
            db.add(IntelligenceLink(company_id=cid, crawler_company_id=180, crawler_job_id=39))
            job = ExtractionJob(company_id=cid, status='completed', stage='completed', steps=[])
            db.add(job); await db.commit()
            step('(seed)', 'IntelligenceLink + completed ExtractionJob')

        async with Session() as db:
            user = await db.get(User, uid)
            step('GET /companies/{id}/profile')
            r = await R_co.get_profile(cid, db, user)
            fs = r['data']['field_status']
            print(f'    -> field_status: {sum(1 for v in fs.values() if v!="not_found")}/{len(fs)} populated')

        async with Session() as db:
            user = await db.get(User, uid)
            step('GET /companies/{id}/intelligence/profile', 'NEW — full crawler depth')
            r = await R_in.intelligence_profile(cid, db, user)
            d = r['data']
            print(f'    -> sections={len(d["sections"])} fields={d["summary"]["total_fields"]}')
            print(f'    -> by_status={d["summary"]["by_status"]}')

        async with Session() as db:
            user = await db.get(User, uid)
            step('GET /companies/{id}/intelligence/report', 'raw passthrough')
            try:
                r = await R_in.intelligence_report(cid, db, user)
                print(f'    -> raw report sections={len(r["data"]["report"]["sections"])}')
            except Exception as e: print(f'    !! {type(e).__name__}: {e}')

        async with Session() as db:
            user = await db.get(User, uid)
            step('POST /companies/{id}/products', 'create product')
            r = await R_pr.add_product(cid, ProductCreate(name='Clay', website_url='https://www.clay.com/'), db, user)
            pid = r['data']['product']['id']; print(f'    -> product_id={pid}')

        async with Session() as db:
            user = await db.get(User, uid)
            step('GET /companies/{id}/products', 'card grid')
            r = await R_pr.products(cid, db, user)
            c = r['data']['products'][0]
            print(f'    -> tags={c["tags"]} price={c["price"]!r} model={c["model"]!r} status={c["status"]}')

        async with Session() as db:
            user = await db.get(User, uid)
            step('GET /products/{id}', 'detail')
            r = await R_pr.detail(pid, db, user)
            d = r['data']
            blanks = [k for k in ('targetAudience','industry','companySize','geography',
                                  'decisionMakers','customerPainPoints') if d['icp'][k] in ('',[],{})]
            print(f'    -> icp blank: {len(blanks)}/6   value_prop.aiInsight={d["value_proposition"]["aiInsight"]!r:40.40}')
            print(f'    -> pricing.plans={len(d["pricing"]["plans"])} pricingModel={d["pricing"]["pricingModel"]!r}')
            print(f'    -> overview.businessModel={d["overview"]["businessModel"]}')

        async with Session() as db:
            user = await db.get(User, uid)
            step('GET /companies/{id}/status')
            r = await R_on.status(cid, db, user)
            print(f'    -> overall={r["data"]["overall_status"]} steps={len(r["data"]["steps"])}')

        async with Session() as db:
            user = await db.get(User, uid)
            step('GET /companies/{id}/conversation')
            r = await R_on.conversation(cid, 100, None, db, user) if False else await R_on.conversation(cid, db=db, user=user)
            print(f'    -> messages={len(r["data"]["messages"])}')

        async with Session() as db:
            user = await db.get(User, uid)
            step('POST /companies/{id}/gap-questions')
            try:
                r = await R_on.generate_gap(cid, db, user)
                qs = r['data']['questions']
                print(f'    -> {len(qs)} questions')
                for q in qs[:3]:
                    print(f'       [{q.get("type")}] {q["question"][:58]} opts={len(q.get("options") or [])}')
            except Exception as e: print(f'    !! {type(e).__name__}: {e}')

        async with Session() as db:
            user = await db.get(User, uid)
            step('PATCH /products/{id}', 'edit + accept')
            p = await db.get(Product, pid)
            body = ProductPatch(revision=p.revision, fields={'description':'Clay automates GTM data enrichment.',
                                'key_features':['Waterfall enrichment','Claygent research agent'],
                                'main_use_case':'Enrich and research accounts at scale.'},
                                accept_fields=['description','key_features','main_use_case'])
            r = await R_pr.patch_product(pid, body, db, user)
            print(f'    -> revision={r["data"]["product"]["revision"]} can_verify={r["data"]["verification"]["can_verify"]}')

        async with Session() as db:
            user = await db.get(User, uid)
            step('POST /products/{id}/verify')
            p = await db.get(Product, pid)
            r = await R_pr.verify_product(pid, VerifyProduct(revision=p.revision, accept_fields=[]), db, user)
            print(f'    -> status={r["data"]["status"]} all_verified={r["data"]["all_products_verified"]}')

        async with Session() as db:
            user = await db.get(User, uid)
            step('POST /companies/{id}/complete')
            r = await R_pr.complete(cid, db, user)
            print(f'    -> status={r["data"]["status"]} next={r["data"]["next_action"]}')

        async with Session() as db:
            user = await db.get(User, uid)
            step('POST /companies/{id}/projects')
            r = await R_pj.create_projects(cid, R_pj.CreateProjects(product_ids=[pid]), db, user)
            print(f'    -> created={r["data"]["created_project_ids"]} redirect={r["data"]["redirect_url"]}')

        async with Session() as db:
            user = await db.get(User, uid)
            step('GET /auth/me equivalent — onboarding stage')
            from app.services.common import onboarding_stage
            co = await db.get(Company, cid)
            print(f'    -> current_user_status={onboarding_stage(co)}')

    async with Session() as db:
        for q in ('DELETE FROM projects WHERE company_id=:c','DELETE FROM pricing_items WHERE company_id=:c',
                  'DELETE FROM field_audits WHERE company_id=:c','DELETE FROM field_claims WHERE company_id=:c',
                  'DELETE FROM gap_questions WHERE company_id=:c','DELETE FROM products WHERE company_id=:c',
                  'DELETE FROM extraction_jobs WHERE company_id=:c','DELETE FROM company_intelligence_links WHERE company_id=:c',
                  'DELETE FROM messages WHERE conversation_id IN (SELECT id FROM conversations WHERE company_id=:c)',
                  'DELETE FROM conversations WHERE company_id=:c','DELETE FROM sources WHERE company_id=:c',
                  'DELETE FROM companies WHERE id=:c'):
            try: await db.execute(text(q), {'c': cid})
            except Exception: pass
        await db.execute(text('DELETE FROM users WHERE id=:u'), {'u': uid})
        await db.commit()
    print('\ncleanup done')

asyncio.run(main())
