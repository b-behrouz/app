// Verify the shared reminder survives hydration, category changes and empty results.
const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('node:fs');
const base=process.env.REVIEW_URL||'http://127.0.0.1:8785';
const message='قبل از مراجعه، شماره تماس و ساعت کاری مرکز رو بررسی کنید.';
(async()=>{const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});try{
fs.mkdirSync('work/visit-notice',{recursive:true});
for(const width of [320,390,1440]){
 const context=await browser.newContext({viewport:{width,height:900}}),page=await context.newPage(),errors=[];
 await context.route('**/*',route=>route.request().url().startsWith(base)?route.continue():route.abort());
 page.on('pageerror',error=>errors.push(error.message));
 const check=async()=>{await page.waitForFunction(()=>document.documentElement.dataset.appReady==='true');assert.equal(await page.locator('.directory-visit-notice').count(),1);assert.equal(await page.locator('.directory-visit-notice').innerText(),message);assert.equal(await page.locator('.directory-visit-notice svg').count(),1);assert.equal(await page.locator('.directory-visit-notice a,.directory-visit-notice button').count(),0);assert(await page.locator('.directory-visit-notice').evaluate(el=>{const list=document.getElementById('center-search-results');return el.compareDocumentPosition(list)&Node.DOCUMENT_POSITION_FOLLOWING}));assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);};
 assert.equal((await page.goto(base+'/')).status(),200);await check();
 const nav=await page.locator('.hamghadam-bottom-nav').boundingBox();
 for(const label of ['مراکز خدماتی','بیمارستان‌ها','داروخانه‌ها','مراکز خدماتی']){
 await page.getByRole('button',{name:label,exact:true}).click();await check();
 assert.equal((await page.reload()).status(),200);await check();
 assert(await page.locator('#center-search-results a[href^="tel:"]').count()>0);
 await page.getByRole('searchbox').fill('هیچمرکزناموجود۹۹۹۹');await page.locator('#center-search-results[data-result-count="0"]').waitFor();await check();
 await page.getByRole('searchbox').fill('');await page.waitForFunction(()=>Number(document.querySelector('#center-search-results').dataset.resultCount)>0);
 }
 const currentNav=await page.locator('.hamghadam-bottom-nav').boundingBox();assert.equal(currentNav.y,nav.y);assert.equal(currentNav.x,nav.x);
 await page.evaluate(()=>document.fonts.ready);await page.screenshot({path:`work/visit-notice/home-${width}.png`});
 const detail=await page.locator('#center-search-results a[href*="/centers/"]').first().getAttribute('href');assert(detail);
 assert.equal((await page.goto(new URL(detail,base).href)).status(),200);await page.waitForFunction(()=>document.documentElement.dataset.appReady==='true');assert.equal(await page.locator('.directory-visit-notice').count(),0);assert.equal((await page.reload()).status(),200);await page.waitForFunction(()=>document.documentElement.dataset.appReady==='true');assert.equal(await page.locator('.directory-visit-notice').count(),0);assert.deepEqual(errors,[]);await context.close();console.log('PASS reminder, categories, reload, empty results, phone links, stable navigation, detail exclusion, no overflow/page errors:',width);
}
const crawler=await browser.newContext({javaScriptEnabled:false}),page=await crawler.newPage();for(const path of ['/','/categories/hospitals/','/categories/pharmacies/']){assert.equal((await page.goto(base+path)).status(),200);assert.equal(await page.locator('.directory-visit-notice').count(),1);assert.equal(await page.locator('.directory-visit-notice').innerText(),message)}await crawler.close();console.log('PASS reminder exists once in all three prerendered category pages without JavaScript.');
}finally{await browser.close()}})().catch(error=>{console.error(error);process.exit(1)});
