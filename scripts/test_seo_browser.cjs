// Start the static site with python3 -m http.server 8765; install Playwright separately.
const {chromium}=require('playwright'); const assert=require('node:assert/strict');
const base=process.env.SEO_TEST_ORIGIN || 'http://127.0.0.1:8765';
(async()=>{
 const b=await chromium.launch({...(process.env.SEO_BROWSER_PATH ? {executablePath:process.env.SEO_BROWSER_PATH} : {}),headless:true});
 const ctx=await b.newContext();
 // Run locally with only site assets; block unrelated external analytics and fonts.
 await ctx.route('**/*',r=>r.request().url().startsWith(base + '/')?r.continue():r.abort());
 const p=await ctx.newPage();const errors=[]; p.on('pageerror',e=>errors.push(e.message));
 const go=async(path,selector)=>{
  const res=await p.goto(base+path);
  assert.equal(res.status(),200,path);
  await p.locator(selector).first().waitFor({timeout:15000});
  await p.waitForTimeout(350);
  console.log(path,await p.locator('article[data-page].active').getAttribute('data-page'),await p.locator('link[rel=canonical]').getAttribute('href'));
 };
 await go('/about/','.about.active .about-text');
 assert.equal(await p.locator('.project-card').count(),0);
 assert.equal(await p.locator('.resume-section').count(),0);
 await p.locator('[data-nav-page=resume]').click(); await p.locator('.resume.active .resume-section').first().waitFor();
 await p.locator('[data-nav-page=projects]').click(); await p.locator('.projects-page.active .project-card').first().waitFor();
 assert.equal(await p.locator('a[href="/writings/en/articles/soulmemory-on-chain-mood-diary/"]').count(),1);
 await p.locator('[data-nav-page=blog]').click(); await p.locator('a[href="/writings/en/announcements/seekase-is-now-available-on-the-solana-dapp-store/"]').first().waitFor();
 await p.locator('[data-nav-page=guides]').click(); await p.locator('.guides-page.active a[data-guide-open]').first().waitFor();
 await p.locator('[data-nav-page=videos]').click(); await p.locator('.videos.active .video-item').first().waitFor();
 await p.locator('[data-nav-page=contact]').click(); await p.locator('.contact.active [data-form]').waitFor();
 await go('/writings/en/announcements/seekase-solana-dapp-store-da-yayinda/','.blog.active h1');
 assert.equal(await p.locator('link[rel=canonical]').getAttribute('href'),'https://koltigin.xyz/writings/en/announcements/seekase-is-now-available-on-the-solana-dapp-store/');
 await go('/writings/en/announcements/seekase-is-now-available-on-the-solana-dapp-store/','.blog.active h1');
 await p.locator('[data-set-lang=tr]:visible').first().click(); await p.waitForURL('**/writings/tr/announcements/seekase-solana-dapp-store-da-yayinda/');
 await go('/guides/ar-io-gateway-telegram-izleme-botu-kurulum-rehberi/TR/','.guide-page.active [data-guide-content] h1, .guide-page.active [data-guide-content] h2');
 assert.equal(await p.locator('link[rel=canonical]').getAttribute('href'),'https://koltigin.xyz/guides/ar-io-gateway-telegram-izleme-botu-kurulum-rehberi/TR/');
 assert.equal(await p.locator('.guide-page.active .guide-status').count(),0);
 console.log('page errors:',errors); assert.deepEqual(errors,[]);
 await b.close();
})().catch(e=>{console.error(e);process.exit(1)});
