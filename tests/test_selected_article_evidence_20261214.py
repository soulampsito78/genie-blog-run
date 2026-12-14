"""Selected public article evidence; network mocked in regression tests."""
from unittest.mock import patch
from selected_article_evidence import fetch_article_evidence, enrich_keysuri_selected, enrich_today_selected
from keysuri_generation_prompt import build_keysuri_generation_prompt
from prompts import build_top3_extraction_prompt
from product_surface_contract import prepare_final_customer_copy, PRODUCT_SURFACE_DIAGNOSTIC_KEY
from source_claim_scope import CLAIM_SCOPE_UNVERIFIED

URL = 'https://news.publisher.test/article'
ARTICLE = ('<html><main><p>Megaspeed denied wrongdoing and NVIDIA said it had not found evidence of illicit transfers. '
           'C4ADS employs 60 to 70 people.</p><p>' + 'Background. ' * 20 + '</p>'
           '<h2>Most Popular</h2><p>Unrelated article about a different company</p></main></html>')


def target(_):
    return ('news.publisher.test', '93.184.216.34', '/article')


def get_ok(host, ip, path, limit):
    if path == '/robots.txt':
        return 200, 'text/plain', b'User-agent: *\nAllow: /\n', ''
    return 200, 'text/html; charset=utf-8', ARTICLE.encode(), ''


def test_extraction_respects_robots_cleans_unrelated_content_and_tracks_evidence():
    with patch('selected_article_evidence._target', side_effect=target), patch('selected_article_evidence._get', side_effect=get_ok):
        ev = fetch_article_evidence(URL)
    assert ev['status'] == 'EXTRACTED' and ev['complete'] is False
    assert '60 to 70 people' in ev['text'] and 'denied wrongdoing' in ev['text']
    assert 'Unrelated article' not in ev['text'] and len(ev['text_sha256']) == 64


def test_robots_denial_and_redirect_are_unavailable_without_article_fetch():
    calls = []
    def denied(host, ip, path, limit):
        calls.append(path)
        return 200, 'text/plain', b'User-agent: *\nDisallow: /\n', ''
    with patch('selected_article_evidence._target', side_effect=target), patch('selected_article_evidence._get', side_effect=denied):
        ev = fetch_article_evidence(URL)
    assert ev['status'] == 'UNAVAILABLE' and ev['reason'] == 'ROBOTS_DISALLOWED'
    assert calls == ['/robots.txt']
    def redirect(host, ip, path, limit):
        return (404, 'text/plain', b'', '') if path == '/robots.txt' else (302, 'text/html', b'', '')
    with patch('selected_article_evidence._target', side_effect=target), patch('selected_article_evidence._get', side_effect=redirect):
        ev = fetch_article_evidence(URL)
    assert ev['status'] == 'UNAVAILABLE' and ev['reason'] == 'HTTP_OR_CONTENT_UNAVAILABLE'



def test_metered_article_is_unavailable_even_if_preview_contains_text():
    def paywall(host, ip, path, limit):
        if path == '/robots.txt':
            return 404, 'text/plain', b'', ''
        return 200, 'text/html', ("<div class='ArticleBody-meteredPaywallPreview'><article>" + "Private preview. " * 20 + "</article></div>").encode(), ''
    with patch('selected_article_evidence._target', side_effect=target), patch('selected_article_evidence._get', side_effect=paywall):
        ev = fetch_article_evidence(URL)
    assert ev['status'] == 'UNAVAILABLE' and ev['reason'] == 'PAYWALL_OR_METERED'
    assert 'text' not in ev


def test_unknown_article_source_stays_unavailable_and_is_not_invented():
    with patch('selected_article_evidence._target', side_effect=OSError('network unavailable')):
        ev = fetch_article_evidence(URL)
    assert ev['status'] == 'UNAVAILABLE' and ev['reason'] == 'FETCH_FAILED'
    assert 'text' not in ev


def test_private_and_mixed_dns_addresses_are_rejected():
    from selected_article_evidence import _target
    import pytest, socket
    def addresses(_host, _port, type):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('93.184.216.34', 443)),
                (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('127.0.0.1', 443))]
    with patch('selected_article_evidence.socket.getaddrinfo', side_effect=addresses):
        with pytest.raises(ValueError, match='NONPUBLIC_ADDRESS'):
            _target(URL)
    for url in ('http://news.publisher.test/a', 'https://user:pw@news.publisher.test/a', 'https://news.publisher.test:8443/a'):
        with pytest.raises(ValueError):
            _target(url)


def test_selected_keysuri_article_reaches_prompt_and_detects_missing_party_denial():
    ev = {'status': 'EXTRACTED', 'text': 'Megaspeed continued to deny wrongdoing, and NVIDIA has not found evidence of illicit transfers. C4ADS employs 60 to 70 people.', 'complete': False}
    pack = {'program_id':'keysuri_global_tech', 'sources':[
        {'source_id':'s1','source_url':URL,'title':'Chip investigation','snippet':'Alleged illegal export.'},
        {'source_id':'s2','source_url':'https://other.test/a','title':'Unrelated','snippet':'Unchanged.'}], 'claims':[]}
    pi = {'program_id':'keysuri_global_tech','source_pack':pack,'top_5_news':{'items':[{'news_id':'n','source_ids':['s1']}]}}
    with patch('selected_article_evidence.fetch_selected_articles', return_value={URL:ev}) as fetch:
        assert enrich_keysuri_selected(pack, pi) == 1
    assert fetch.call_args.args[0] == [URL]
    assert 'article_evidence' not in pack['sources'][1]
    assert '60 to 70 people' in build_keysuri_generation_prompt(pi)
    payload = {'top_5_news':{'items':[{'news_id':'n','headline':'반출 의혹', 'summary':'메가스피드가 불법 반출 의혹을 부인했습니다.'}]}}
    diag = prepare_final_customer_copy('keysuri_global_tech',payload,source_input=pi)[PRODUCT_SURFACE_DIAGNOSTIC_KEY]
    assert CLAIM_SCOPE_UNVERIFIED in diag['issue_codes']


def test_today_selected_article_reaches_extraction_prompt_without_mutating_original():
    ev = {'status':'EXTRACTED','text':'A scheduled signing remains uncompleted.', 'complete':False}
    source = {'target_date':'2026-12-14','top_market_news':[{'headline':'Expected signing','url':URL}]}
    with patch('selected_article_evidence.fetch_selected_articles',return_value={URL:ev}):
        result = enrich_today_selected(source)
    assert 'article_evidence' not in source['top_market_news'][0]
    assert 'A scheduled signing remains uncompleted' in build_top3_extraction_prompt(result)


def test_article_range_and_individual_denials_are_checked_together():
    evidence = {'status':'EXTRACTED','text':"Megaspeed has continued to deny wrongdoing, and Nvidia has so far said it hasn't found evidence of illicit transfers. C4ADS employs 60 to 70 people.", 'complete':False}
    source = {'program_id':'keysuri_global_tech','source_pack':{'sources':[{'source_id':'s','source_url':URL,'title':'Chip export investigation','article_evidence':evidence}]},'top_5_news':{'items':[{'news_id':'n','source_ids':['s']}]}}
    bad = {'top_5_news':{'items':[{'news_id':'n','headline':'칩 반출 의혹','summary':'메가스피드는 의혹을 부인했다. 연구진은 60명이다.'}]}}
    result = prepare_final_customer_copy('keysuri_global_tech',bad,source_input=source)[PRODUCT_SURFACE_DIAGNOSTIC_KEY]
    reasons = ' '.join(str(x) for x in result.get('findings',[]))
    assert CLAIM_SCOPE_UNVERIFIED in result['issue_codes']
    # Findings are checked directly because a single code may carry both reasons.
    from source_claim_scope import inspect_source_scope
    findings = inspect_source_scope([],mode='keysuri_global_tech',payload=bad,source_input=source)
    assert any('엔비디아' in x[2] for x in findings)
    assert any('인원 범위' in x[2] for x in findings)


def test_redirect_to_private_address_is_not_followed():
    from selected_article_evidence import _target as actual_target
    import socket
    def target_with_public_original(url):
        if url == URL:
            return ('news.publisher.test', '93.184.216.34', '/article')
        return actual_target(url)
    def redirect(host, ip, path, limit):
        if path == '/robots.txt':
            return 404, 'text/plain', b'', ''
        return 302, 'text/html', b'', 'https://127.0.0.1/secret'
    def resolve(host, port, type):
        return [(socket.AF_INET,socket.SOCK_STREAM,6,'',('127.0.0.1',443))]
    with patch('selected_article_evidence._target', side_effect=target_with_public_original), \
         patch('selected_article_evidence._get', side_effect=redirect) as get, \
         patch('selected_article_evidence.socket.getaddrinfo', side_effect=resolve):
        ev = fetch_article_evidence(URL)
    assert ev['status'] == 'UNAVAILABLE'
    assert get.call_count == 2  # original robots and article only; never private host


def test_more_than_five_selected_sources_are_not_silently_discarded():
    from selected_article_evidence import fetch_selected_articles
    urls = [f'https://news{i}.publisher.test/article' for i in range(7)]
    def fetch(url):
        return {'url':url, 'status':'EXTRACTED', 'text':'article'}
    with patch('selected_article_evidence.fetch_article_evidence',side_effect=fetch):
        result = fetch_selected_articles(urls)
    assert set(result) == set(urls)
    assert all(result[url]['status'] == 'EXTRACTED' for url in urls)


def test_primary_sources_are_requested_before_secondary_sources():
    rows = [{'source_id':x, 'source_url':f'https://{x}.publisher.test/a'} for x in ('extra','one','two')]
    pack = {'sources':rows}
    pi = {'top_5_news':{'items':[{'source_ids':['one','extra']},{'source_ids':['two']}]}}
    with patch('selected_article_evidence.fetch_selected_articles',return_value={}) as fetch:
        enrich_keysuri_selected(pack,pi)
    assert fetch.call_args.args[0] == ['https://one.publisher.test/a','https://two.publisher.test/a','https://extra.publisher.test/a']


def test_malformed_article_evidence_does_not_crash_or_certify():
    from source_claim_scope import selected_source_evidence
    original = {'source_pack':{'sources':[{'source_id':'s','article_evidence':'unexpected'}]},'top_5_news':{'items':[{'news_id':'n','source_ids':['s']}]}}
    result = selected_source_evidence(original)[0]
    assert result['article_evidence']['status'] == 'UNAVAILABLE'
    assert result['evidence_scope'] == 'RSS_METADATA_ONLY'
