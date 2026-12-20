const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium, webkit} = require(require.resolve('playwright', {paths:[process.env.GRAF_NODE_MODULES || process.cwd()]}));
const assets = path.join(__dirname, '../../src/twobrain_rec_server/cabinet/static/cabinet');
(async () => {
  const browser = await (process.env.GRAF_BROWSER === 'webkit' ? webkit : chromium).launch({headless:true});
  try {
    for (const width of [320, 390, 480, 1440]) for (const colorScheme of ['light', 'dark']) {
      const page = await browser.newPage({viewport:{width,height:800},colorScheme});
      page.setDefaultTimeout(5000);
      const mutations=[], errors=[];
      let version=1, audience='invite_only', scope='summary_only', grants=[], invitations=[], savedLink=true, workspaceEnabled=false, linkEnabled=true, holdAccess=null, holdPeople=null, accessFailed=false, generalFailed=false, revokeFailed=false;
      let releaseGeneral;const generalGate=new Promise(resolve=>{releaseGeneral=resolve;});
      const fingerprint=()=>version.toString(16).padStart(64,'0');
      const link=()=>!savedLink?{state:'absent',grant_id:null,version:0,content_scope:'summary_only'}:audience==='link'?{state:'active',grant_id:'synthetic-link',version,content_scope:scope,share_url:'https://graf.test/synthetic-reader',expires_at:'2026-12-01T00:00:00Z'}:{state:width===320?'expired':'replacement_required',grant_id:'old-link',version,content_scope:'summary_only'};
      const general=()=>({audience,content_scope:scope,fingerprint:fingerprint(),capabilities:{workspace:workspaceEnabled,link:linkEnabled},link:link()});
      page.on('pageerror',e=>errors.push(e.message));
      // Light runs exercise the native prompt fallback; dark runs exercise the shared confirmation dialog.
      const useDialog=colorScheme==='dark',confirmTexts=[];
      const answer=async accept=>{
        if(useDialog){await page.evaluate(value=>{window.__grafConfirmAnswer=value;},accept);return;}
        page.removeAllListeners('dialog');page.on('dialog',dialog=>{confirmTexts.push(dialog.message());return accept?dialog.accept():dialog.dismiss();});
      };
      if(useDialog){
        page.on('dialog',dialog=>{errors.push('Native prompt shown instead of the confirmation dialog: '+dialog.message());dialog.dismiss();});
        await page.addInitScript(()=>{
          window.__grafConfirmAnswer=true;window.__grafConfirmTexts=[];
          new MutationObserver(()=>document.querySelectorAll('dialog[data-graf-confirm-dialog]:not([data-answered])').forEach(dialog=>{
            if(window.__grafConfirmManual)return;
            dialog.dataset.answered='true';window.__grafConfirmTexts.push(dialog.textContent);
            dialog.querySelector(window.__grafConfirmAnswer?'[data-confirm-accept]':'[data-confirm-cancel]').click();
          })).observe(document,{childList:true,subtree:true});
        });
      }else await answer(true);
      const loadSharing=async()=>{
        if(useDialog)await page.addScriptTag({path:path.join(assets,'confirm-dialog.js')});
        await page.addScriptTag({path:path.join(assets,'summary-sharing.js')});
      };
      const shownConfirmTexts=async()=>useDialog?page.evaluate(()=>window.__grafConfirmTexts):confirmTexts;
      await page.route('**/*',async route=>{
        const request=route.request(), url=new URL(request.url());
        if(url.pathname==='/share')return route.fulfill({contentType:'text/html',body:'<meta charset="utf-8"><meta name="graf-time-user" content="owner"><meta name="graf-workspace" content="workspace"><link rel="stylesheet" href="/cabinet.css">'+'<div class="app-shell desktop-embedded"><main class="main detail-page-main"><div class="meeting-detail-header">'+fs.readFileSync(process.argv[2],'utf8')+'</div></main><section class="playback-bar" style="height:180px">Проигрыватель</section></div><button hidden data-export-dialog-open onclick="window.exportOpened=true;window.exportReturnsToShare=this.exportReturnFocus?.hasAttribute(\'data-share-dialog-open\')===true">Экспорт</button><dialog data-content-export-dialog><form data-content-export-form><label>Формат<select><option>TXT</option></select></label></form></dialog>'});
        if(url.pathname==='/cabinet.css')return route.fulfill({contentType:'text/css',body:fs.readFileSync(path.join(assets,'cabinet.css'),'utf8')});
        const base='/api/v1/cabinet/meetings/synthetic-meeting';
        if(request.method()!=='GET')mutations.push({path:url.pathname,method:request.method(),body:request.postDataJSON()});
        if(url.pathname===base+'/sharing/general-access'){
          if(generalFailed)return route.fulfill({status:503,json:{detail:'unavailable'}});
          if(request.method()==='GET')await generalGate;
          if(request.method()==='POST'){
            const body=request.postDataJSON();assert.equal(body.expected_fingerprint,fingerprint());audience=body.audience;scope=body.content_scope;version++;
          }
          return route.fulfill({json:general()});
        }
        if(url.pathname===base+'/access'){if(holdAccess)await holdAccess;if(accessFailed)return route.fulfill({status:503,json:{detail:'unavailable'}});return route.fulfill({json:{share:{active_grants:grants,active_invitations:invitations,can_manage_roles:true}}});}
        if(url.pathname===base+'/summary-sharing/batches'&&request.method()==='POST')return route.fulfill({json:{batch_id:'synthetic-batch',recipients:[{email:'recipient@example.test',state:'accepted'}],can_cancel:false}});
        if(url.pathname.endsWith('/auto-send'))return route.fulfill({json:{state:'off',rules:{},roster:[]}});
        if(url.pathname.endsWith('/recipients')){if(holdPeople)await holdPeople;return route.fulfill({json:{recipients:[{user_id:'synthetic-person',email:'person@example.test',display_label:'Учебный получатель'}]}});}
        if(url.pathname.startsWith(base+'/share-invitations/')&&request.method()==='DELETE'){invitations=invitations.filter(invitation=>invitation.invitation_id!==url.pathname.split('/').at(-1));return route.fulfill({status:204});}
        if(url.pathname===base+'/share-invitations'&&request.method()==='POST')return route.fulfill({status:202,json:{status:'pending'}});
        if(url.pathname===base+'/shares'&&request.method()==='POST'){
          const body=request.postDataJSON();grants=[{...body,grant_id:'synthetic-grant',version:1,display_name:'Учебный получатель'}];return route.fulfill({json:{grant:grants[0]}});
        }
        if(url.pathname.endsWith('/synthetic-grant/permissions')){assert.equal(request.postDataJSON().expected_version,grants[0].version);Object.assign(grants[0],request.postDataJSON());grants[0].version++;return route.fulfill({json:grants[0]});}
        if(url.pathname.endsWith('/synthetic-grant')&&request.method()==='DELETE'){if(revokeFailed)return route.fulfill({status:503,json:{detail:'unavailable'}});assert.equal(Number(url.searchParams.get('expected_version')),grants[0].version);grants=[];return route.fulfill({status:204});}
        if(url.pathname.endsWith('/link/scope')){assert.equal(request.postDataJSON().expected_version,version);scope=request.postDataJSON().content_scope;version++;return route.fulfill({json:link()});}
        if(url.pathname.endsWith('/link'))return route.fulfill({json:link()});
        return route.abort();
      });
      await page.goto('https://graf.test/share');
      await page.evaluate(()=>Object.defineProperty(navigator,'clipboard',{value:{writeText:async text=>{window.copied=text;}}}));
      await loadSharing();
      assert.equal(await page.locator('[data-sharing-access-summary]').textContent(),'Загрузка…');
      assert.equal(await page.locator('[data-sharing-access-details]').evaluate(el=>el.open),false);
      assert.equal(await page.locator('[data-sharing-scope]').isDisabled(),true);
      assert.equal(await page.locator('[data-summary-share-copy]').isDisabled(),true);
      releaseGeneral();
      await page.locator('[data-sharing-audience] option[value=workspace]:disabled').waitFor({state:'attached'});
      await page.locator('[data-sharing-scope]:enabled').waitFor({state:'attached'});
      await page.getByText('Владелец: вы',{exact:true}).waitFor();
      const inviteButton=page.getByRole('button',{name:'Пригласить',exact:true});
      await inviteButton.hover();
      assert(await inviteButton.evaluate(el=>{
        const luminance=color=>{
          const channels=color.match(/[\d.]+/g).slice(0,3).map(value=>Number(value)/255).map(value=>value<=0.04045?value/12.92:((value+0.055)/1.055)**2.4);
          return channels[0]*0.2126+channels[1]*0.7152+channels[2]*0.0722;
        };
        const style=getComputedStyle(el),foreground=luminance(style.color),background=luminance(style.backgroundColor);
        return (Math.max(foreground,background)+0.05)/(Math.min(foreground,background)+0.05)>=4.5;
      }),'Invite hover text must keep readable contrast in both themes');
      const panel = page.locator('[data-summary-share-dialog]');
      const panelBox = await panel.boundingBox(), cabinetBox = await page.locator('main').boundingBox();
      assert(panelBox.y + panelBox.height <= cabinetBox.y + cabinetBox.height, 'Sharing panel must fit above the player');
      assert.equal(await panel.evaluate(el=>el.scrollWidth<=el.clientWidth+1),true,'Panel must not overflow horizontally');
      assert.equal(await page.locator('[data-sharing-block="access"] h3').textContent(),'Кто видит');
      assert.equal(await page.locator('[data-sharing-block="link"] h3').textContent(),'Ссылка');
      assert.equal(await page.locator('[role=tablist], [role=tab], .sharing-options').count(),0,'No tabs or advanced-settings disclosure remain');
      assert.equal(await page.locator('[data-sharing-invite-role]').isVisible(),true);
      assert.equal(await page.locator('[data-sharing-invite-role]').inputValue(),'viewer');
      assert.equal(await page.locator('[data-sharing-audience-description]').isVisible(),true);
      assert.equal(await page.locator('[data-sharing-audience]').evaluate(el=>getComputedStyle(el).appearance),'none');
      assert(await page.locator('.sharing-audience-control').evaluate(el=>{const field=el.getBoundingClientRect();return field.height>=40&&Array.from(el.querySelectorAll('svg')).every(icon=>{const r=icon.getBoundingClientRect();return r.left>=field.left&&r.right<=field.right&&Math.abs(r.top+r.height/2-field.top-field.height/2)<1;});}),'Audience icons must be centered inside the field');
      assert.equal(await page.locator('[data-sharing-scope]').isVisible(),true);
      assert.equal(await page.locator('[data-summary-share-expiry]').isVisible(),true);
      await page.locator('[data-summary-share-copy]').click({trial:true});
      assert.equal(mutations.length,0,'Opening must not grant access');
      assert.equal(await page.locator('[data-summary-share-copy]').textContent(),'Скопировать ссылку','Closed audience must not promise renewal or rotation');
      await page.locator('[data-sharing-scope]').selectOption('full_meeting');
      assert.equal(mutations.length,0,'Selecting unpublished scope must not publish');
      await page.getByRole('button',{name:'Скопировать ссылку',exact:true}).click();
      await page.getByText('Ссылка скопирована',{exact:true}).waitFor();
      assert.equal(mutations.length,0,'Copying an invitation-only link must not publish');
      assert.equal(audience,'invite_only');
      assert.equal(await page.evaluate(()=>window.copied),'https://graf.test/shared-meetings/synthetic-meeting?workspace_id=workspace');
      await answer(false);
      await page.getByRole('combobox',{name:'Общий доступ',exact:true}).selectOption('link');
      await page.locator('[data-summary-share-dialog][aria-busy=false]').waitFor();
      assert.equal(audience,'invite_only');assert.equal(mutations.length,0,'Cancelled publication must not mutate');
      if(width===320)assert((await shownConfirmTexts()).some(text=>text.includes('Ссылка снова будет действовать 30 дней.')),'The renewal note must be part of the confirmation text');
      await answer(true);
      workspaceEnabled=true;
      await page.getByRole('combobox',{name:'Общий доступ',exact:true}).selectOption('link');
      await page.getByText('Общий доступ сохранён',{exact:true}).waitFor();
      assert.equal(audience,'link');assert.equal(scope,'full_meeting');
      await page.getByRole('button',{name:'Скопировать ссылку',exact:true}).click();
      await page.getByText('Ссылка скопирована',{exact:true}).waitFor();
      const savedVersion=version;
      await page.getByRole('button',{name:'Скопировать ссылку',exact:true}).click();
      await page.getByText('Ссылка скопирована',{exact:true}).waitFor();
      assert.equal(version,savedVersion,'Copy must preserve link version');
      await page.getByRole('combobox',{name:'Материалы общего доступа'}).selectOption('summary_only');
      await page.getByText('Состав материалов изменён',{exact:true}).waitFor();
      assert.equal(scope,'summary_only');
      const external = 'external@example.test';
      const filePermissions = page.locator('[data-sharing-invite-export]');
      await page.locator('[data-sharing-invite-role]').selectOption('viewer');
      assert.equal(await filePermissions.isChecked(),false);
      for (const allowFiles of [false, true]) {
        if(allowFiles)await filePermissions.check();
        await page.locator('[data-sharing-person]').fill(external);
        const [response] = await Promise.all([
          page.waitForResponse(response=>new URL(response.url()).pathname.endsWith('/share-invitations')&&response.request().method()==='POST'),
          page.getByRole('button',{name:'Пригласить',exact:true}).click(),
        ]);
        assert.equal(response.status(),202);
        assert.deepEqual(response.request().postDataJSON(),{
          address:external,content_scope:'full_meeting',can_comment:false,can_edit:false,can_download:allowFiles,can_export:allowFiles
        });
        await page.locator('[data-summary-share-dialog][aria-busy=false]').waitFor();
      }
      await filePermissions.uncheck();
      await page.locator('[data-sharing-person]').fill('person');
      await page.getByRole('option',{name:/Учебный получатель/}).click();
      await page.locator('[data-sharing-invite-role]').selectOption('commenter');
      await page.getByRole('button',{name:'Пригласить',exact:true}).click();
      await page.locator('[data-sharing-access-details] > summary').click();
      await page.getByRole('combobox',{name:'Права Учебный получатель',exact:true}).waitFor();
      const invitation=mutations.find(x=>x.path.endsWith('/shares'));
      assert.equal(invitation.body.can_comment,true);assert.equal(invitation.body.can_edit,false);assert.equal(invitation.body.can_download,false);
      await page.getByRole('combobox',{name:'Права Учебный получатель',exact:true}).focus();
      await page.getByRole('combobox',{name:'Права Учебный получатель',exact:true}).selectOption('summary');
      await page.getByText('Права изменены',{exact:true}).waitFor();
      assert.equal(await page.locator('[data-sharing-access-details]').evaluate(el=>el.open),true);
      assert.equal(await page.locator('[data-sharing-access-summary]').textContent(),'Вы · Доступ: 1 · Приглашения: 0');
      assert.equal(grants[0].content_scope,'summary_only');assert.equal(grants[0].can_comment,false);
      assert.equal(await page.locator('[data-summary-share-title]').evaluate(el=>el===document.activeElement),true,'Replacing a focused role must preserve dialog keyboard focus');
      await page.keyboard.press('Escape');assert.equal(await panel.isVisible(),false);
      await panel.evaluate(el=>el.show());
      let releaseAccess;holdAccess=new Promise(resolve=>{releaseAccess=resolve;});
      const accessRequested=page.waitForRequest(request=>new URL(request.url()).pathname==='/api/v1/cabinet/meetings/synthetic-meeting/access');
      await page.getByRole('combobox',{name:'Права Учебный получатель',exact:true}).focus();
      await page.getByRole('combobox',{name:'Права Учебный получатель',exact:true}).selectOption('viewer');
      await accessRequested;
      await page.locator('[data-sharing-person]').focus();releaseAccess();holdAccess=null;
      await page.getByText('Права изменены',{exact:true}).waitFor();
      assert.equal(await page.locator('[data-sharing-person]').evaluate(el=>el===document.activeElement),true,'A delayed access response must not steal focus moved outside the list');
      revokeFailed=true;
      await page.getByRole('button',{name:/^Отозвать/}).click();
      await page.locator('[data-share-status][data-tone=error]').waitFor();
      assert.equal(grants.length,1,'Failed revocation must preserve access');
      assert.equal(await page.locator('[data-sharing-access-summary]').textContent(),'Вы · Доступ: 1 · Приглашения: 0');
      assert.equal(await page.locator('[data-sharing-access-details]').evaluate(el=>el.open),true);
      revokeFailed=false;
      await page.getByRole('button',{name:/^Отозвать/}).focus();
      await page.getByRole('button',{name:/^Отозвать/}).press('Enter');
      await page.getByText('Доступ отозван',{exact:true}).waitFor();assert.equal(grants.length,0);
      assert.equal(await page.locator('[data-sharing-access-summary]').textContent(),'Владелец: вы');
      assert.equal(await page.locator('[data-summary-share-title]').evaluate(el=>el===document.activeElement),true,'Revoking the focused row must preserve dialog keyboard focus');
      await page.keyboard.press('Escape');assert.equal(await panel.isVisible(),false);
      await panel.evaluate(el=>el.show());
      linkEnabled=false;
      await page.getByRole('combobox',{name:'Общий доступ',exact:true}).selectOption('workspace');
      await page.getByText('Общий доступ сохранён',{exact:true}).waitFor();
      const beforeWorkspaceCopy=mutations.length;
      await page.getByRole('button',{name:'Скопировать ссылку',exact:true}).click();
      await page.getByText('Ссылка скопирована',{exact:true}).waitFor();
      assert.equal(audience,'workspace');assert.equal(mutations.length,beforeWorkspaceCopy,'Copying workspace link must preserve access');
      assert.equal(await page.locator('[data-sharing-access-summary]').textContent(),'Владелец: вы','Empty personal access must not deny workspace access');
      assert.equal(await page.evaluate(()=>window.copied),'https://graf.test/shared-meetings/synthetic-meeting?workspace_id=workspace');
      await page.evaluate(()=>{navigator.clipboard.writeText=async()=>{throw new Error('Clipboard denied');};});
      await page.getByRole('button',{name:'Скопировать ссылку',exact:true}).click();
      await page.getByText('Выделите и скопируйте ссылку.',{exact:true}).waitFor();
      assert.equal(await page.locator('[data-summary-share-url]').isVisible(),true);
      assert.equal(await page.locator('[data-sharing-link-label]').textContent(),'Ссылка с проверкой доступа');
      assert.equal(await page.locator('[data-summary-share-url]').inputValue(),'https://graf.test/shared-meetings/synthetic-meeting?workspace_id=workspace');
      assert.equal(audience,'workspace');assert.equal(mutations.length,beforeWorkspaceCopy);
      await page.locator('[data-sharing-person]').fill('черновик');
      const exportEntry=page.getByRole('button',{name:'Экспорт и файлы…',exact:true});
      assert.equal(await exportEntry.isVisible(),true,'One export entry is offered next to the sharing controls');
      await exportEntry.click();
      assert.equal(await page.locator('[data-summary-share-dialog]').isVisible(),false,'The sharing dialog hands over to the export dialog');
      assert.equal(await page.evaluate(()=>window.exportOpened===true),true);
      assert.equal(await page.evaluate(()=>window.exportReturnsToShare===true),true,'Closing export returns focus to the sharing control, not to the hidden menu item');
      assert.equal(mutations.length,beforeWorkspaceCopy,'Opening export must not change access');
      assert.equal(await page.locator('[data-content-export-dialog] [data-content-export-form]').count(),1);
      assert.equal(await page.evaluate(()=>document.activeElement?.hasAttribute('data-share-dialog-open')),true);
      assert.deepEqual(errors,[]);
      // A saved summary link keeps its scope; the new-action default only applies without one.
      audience='invite_only';scope='summary_only';grants=[];savedLink=false;mutations.length=0;linkEnabled=true;
      await page.reload();
      await page.evaluate(()=>Object.defineProperty(navigator,'clipboard',{value:{writeText:async text=>{window.copied=text;}}}));
      await loadSharing();
      await page.locator('[data-sharing-audience]:enabled').waitFor();
      assert.equal(await page.locator('[data-sharing-invite-role]').inputValue(),'viewer');
      assert.equal(await page.locator('[data-sharing-scope]').inputValue(),'full_meeting');
      assert.equal(await page.locator('[data-sharing-invite-export]').isChecked(),false);
      assert.equal(await page.locator('[data-summary-share-expiry]').inputValue(),'30');
      assert.equal(mutations.length,0);
      await filePermissions.check();
      await page.locator('[data-sharing-invite-role]').selectOption('summary');
      assert.equal(await filePermissions.isChecked(),false);
      assert.equal(await filePermissions.isDisabled(),true);
      assert((await page.locator('[data-sharing-invite-description]').innerText()).includes('без расшифровки и записи'));
      let releasePeople;holdPeople=new Promise(resolve=>{releasePeople=resolve;});
      const peopleRequested=page.waitForRequest(request=>new URL(request.url()).pathname.endsWith('/recipients'));
      await page.locator('[data-sharing-person]').fill(external);
      await peopleRequested;
      await page.locator('[data-sharing-invite-form]').getByRole('button',{name:'Пригласить',exact:true}).click();
      await page.getByText('Приглашение отправлено',{exact:true}).waitFor();
      const peopleResponded=page.waitForResponse(response=>new URL(response.url()).pathname.endsWith('/recipients'));
      releasePeople();holdPeople=null;await peopleResponded;
      await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
      assert.equal(await page.locator('[data-sharing-people]').isVisible(),false,'Late search must not reopen suggestions after invitation');
      assert.deepEqual(mutations.at(-1).body,{address:external,content_scope:'summary_only',can_comment:false,can_edit:false,can_download:false,can_export:false});
      await page.locator('[data-sharing-invite-role]').selectOption('viewer');
      assert.equal(await filePermissions.isChecked(),false);
      assert.equal(await filePermissions.isDisabled(),false);
      mutations.length=0;
      await page.getByRole('button',{name:'Скопировать ссылку',exact:true}).click();
      await page.getByText('Ссылка скопирована',{exact:true}).waitFor();
      assert.equal(mutations.length,0);
      await page.locator('[data-sharing-person]').fill(external);
      await page.locator('[data-sharing-invite-form]').getByRole('button',{name:'Пригласить',exact:true}).click();
      await page.getByText('Приглашение отправлено',{exact:true}).waitFor();
      assert.deepEqual(mutations.at(-1).body,{address:external,content_scope:'full_meeting',can_comment:false,can_edit:false,can_download:false,can_export:false});
      await page.getByRole('combobox',{name:'Общий доступ',exact:true}).selectOption('link');
      await page.getByText('Общий доступ сохранён',{exact:true}).waitFor();
      assert.equal(mutations.at(-1).body.content_scope,'full_meeting');
      assert(await page.locator('[data-sharing-scope]').isVisible());
      if(width>=480){if(process.env.GRAF_SHARING_SCREENSHOTS)await panel.screenshot({path:path.join(process.env.GRAF_SHARING_SCREENSHOTS,`full-${width}-${colorScheme}.png`)});assert(panelBox.y+panelBox.height<=cabinetBox.y+cabinetBox.height+1,'Full-meeting sharing must stay above the player '+JSON.stringify(await panel.evaluate(el=>({height:el.clientHeight,scroll:el.scrollHeight}))));}
      assert((await page.locator('[data-sharing-audience-description]').innerText()).includes('Вход не нужен'));
      await page.addStyleTag({content:'.summary-share-dialog {font-size:200%;}'});
      assert(await page.locator('.sharing-block').evaluateAll(blocks=>blocks.every(el=>el.scrollWidth<=el.clientWidth+1)),'Sharing blocks must not overflow at 200% text');
      await page.getByRole('button',{name:'Скопировать ссылку',exact:true}).focus();
      await page.getByRole('button',{name:'Скопировать ссылку',exact:true}).scrollIntoViewIfNeeded();
      const copyBox=await page.locator('[data-summary-share-copy]').boundingBox();
      const mainBox=await page.locator('main').boundingBox();
      const pinnedHeading=await page.locator('.sharing-dialog-heading').boundingBox();
      const scrolledPanel=await panel.boundingBox();
      assert(pinnedHeading.y>=scrolledPanel.y&&pinnedHeading.y+pinnedHeading.height<=scrolledPanel.y+scrolledPanel.height,'Sharing tabs and close must stay visible while scrolling advanced controls');
      assert(copyBox.y>=0&&copyBox.y+copyBox.height<=mainBox.y+mainBox.height+1,'Footer must remain reachable at 200% text');
      await page.locator('[data-summary-share-expiry]').focus();
      const expiryFocus=await page.locator('[data-summary-share-expiry]').boundingBox();
      const focusHeading=await page.locator('.sharing-dialog-heading').boundingBox();
      const focusFooter=await page.locator('.sharing-dialog-actions').boundingBox();
      assert(expiryFocus.y>=focusHeading.y+focusHeading.height-1&&expiryFocus.y+expiryFocus.height<=focusFooter.y+1,'Pinned edges must not hide a focused advanced field at 200% text');
      assert(await page.locator('[data-summary-share-dialog]').evaluate(el=>el.scrollWidth<=el.clientWidth+1),'Text enlargement must not create horizontal overflow');
      assert(await page.locator('[data-sharing-audience]').evaluate(el=>{const field=el.getBoundingClientRect();const icon=el.parentElement.querySelector('svg').getBoundingClientRect();return Math.abs(field.top+field.height/2-icon.top-icon.height/2)<1;}));
      await page.keyboard.press('Escape');
      assert.equal(await page.evaluate(()=>document.activeElement?.hasAttribute('data-share-dialog-open')),true);
      assert.deepEqual(errors,[]);
      for(const target of ['workspace','link']){
        audience='invite_only';scope='summary_only';grants=[];savedLink=false;mutations.length=0;
        await page.reload();
        await loadSharing();
        await page.locator('[data-sharing-scope]:enabled').waitFor();
        assert.equal(await page.locator('[data-sharing-scope]').isVisible(),true);
        assert.equal(await page.locator('[data-sharing-scope]').inputValue(),'full_meeting');
        await page.locator('[data-sharing-scope]').selectOption('summary_only');
        assert.equal(mutations.length,0,'Choosing materials before publication must only change the draft');
        await answer(false);
        await page.locator('[data-sharing-audience]').selectOption(target);
        await page.locator('[data-summary-share-dialog][aria-busy=false]').waitFor();
        assert.equal(audience,'invite_only');assert.equal(mutations.length,0);
        assert.equal(await page.locator('[data-sharing-scope]').inputValue(),'summary_only','Cancelled publication must retain the chosen materials');
        await answer(true);
        await page.locator('[data-sharing-audience]').selectOption(target);
        await page.getByText('Общий доступ сохранён',{exact:true}).waitFor();
        assert.equal(mutations.length,1,'Summary sharing must not require a temporary full-meeting grant');
        assert.equal(mutations[0].body.audience,target);
        assert.equal(mutations[0].body.content_scope,'summary_only');
        assert.equal(scope,'summary_only');
      }
      // The populated state from the user's report must fit inside each row, not just the dialog.
      for (const pendingCount of [3,15]) {
        audience='invite_only';
        const longName='Учебный участник с очень длинным именем для проверки переноса';
        grants=[{grant_id:'long-person',version:1,display_name:longName,content_scope:'full_meeting'}];
        invitations=Array.from({length:pendingCount},(_,index)=>({invitation_id:'pending-'+index,
          display_label:index===0?'long-address@'+'verylongdomain'.repeat(10)+'.example.test':`person-${index}@department.example.test`,
          content_scope:index===1?'summary_only':'full_meeting',status:index===2?'outcome_unknown':'pending'}));
        await page.reload();
        await loadSharing();
        await page.locator('[data-sharing-access-list] .share-viewer-row').nth(pendingCount).waitFor({state:'attached'});
        assert.equal(await page.locator('[data-sharing-access-details]').evaluate(el=>el.open),false);
        assert.equal(await page.locator('[data-sharing-access-summary]').textContent(),`Вы · Доступ: 1 · Приглашения: ${pendingCount}`);
        await panel.evaluate(el=>el.scrollTop=0);
        const initialPanel=await panel.boundingBox();
        const initialCopy=await page.locator('[data-summary-share-copy]').boundingBox();
        assert(initialCopy.y>initialPanel.y&&initialCopy.y>(await page.locator('[data-sharing-access-details] > summary').boundingBox()).y,'Copy sits in the link block, after the access block');
        if(process.env.GRAF_SHARING_SCREENSHOTS){
          fs.mkdirSync(process.env.GRAF_SHARING_SCREENSHOTS,{recursive:true});
          await page.screenshot({path:path.join(process.env.GRAF_SHARING_SCREENSHOTS,`owner-${width}-${colorScheme}-${pendingCount}.png`)});
        }
        const beforeList=mutations.length;
        if(width===1440){
          for(const selector of ['[data-sharing-person]','[data-sharing-invite-role]','[data-sharing-audience]','[data-sharing-scope]','[data-sharing-access-details] > summary']){
            const box=await page.locator(selector).boundingBox();
            assert(box.y>=initialPanel.y&&box.y+box.height<=initialPanel.y+initialPanel.height+1,selector+' must be visible on the first screen');
          }
        }
        const disclosure=page.locator('[data-sharing-access-details] > summary');
        await disclosure.focus();await disclosure.press('Space');
        assert.equal(await page.locator('[data-sharing-access-details]').evaluate(el=>el.open),true);
        await disclosure.press('Space');
        assert.equal(await page.locator('[data-sharing-access-details]').evaluate(el=>el.open),false);
        await disclosure.press('Enter');
        assert.equal(mutations.length,beforeList,'Expanding the list must not change access');
        assert.equal(await page.locator('[data-sharing-access-details]').evaluate(el=>el.open),true);
        if(process.env.GRAF_SHARING_SCREENSHOTS)await panel.screenshot({path:path.join(process.env.GRAF_SHARING_SCREENSHOTS,`owner-expanded-${width}-${colorScheme}-${pendingCount}.png`)});
        assert(await page.locator('[data-sharing-access-list] .share-viewer-row').evaluateAll(rows=>rows.every(row=>{
          const bounds=row.getBoundingClientRect();
          return [...row.children].every(child=>{const r=child.getBoundingClientRect();return r.left>=bounds.left-1&&r.right<=bounds.right+1&&child.scrollWidth<=child.clientWidth+1;});
        })),'Every identity and action must stay within its own populated row');
        assert.equal(await page.getByRole('combobox',{name:'Права '+longName,exact:true}).evaluate(el=>getComputedStyle(el).appearance),'none');
        const lastAction=page.locator('[data-sharing-access-list] .share-viewer-row').last().getByRole('button');
        await lastAction.focus();
        const focusedAction=await lastAction.boundingBox();
        const fixedCopy=await page.locator('.sharing-dialog-actions').boundingBox();
        assert(focusedAction.y+focusedAction.height<=fixedCopy.y+1,'Pinned footer must not hide the focused invitation action');
        const fixedHeading=await page.locator('.sharing-dialog-heading').boundingBox();
        assert(focusedAction.y>=fixedHeading.y+fixedHeading.height-1,'Pinned heading must not hide the focused invitation action');
        if(width===480){
          await page.evaluate(()=>Object.defineProperty(navigator,'clipboard',{value:{writeText:async text=>{window.copied=text;}}}));
          const player=page.locator('.playback-bar');
          await player.evaluate(el=>{
            el.innerHTML='<audio data-audio-player></audio><details open data-speaker-tracks><summary>Спикеры</summary><input type="checkbox" checked data-speaker-selected></details>';
            const audio=el.querySelector('audio');audio.currentTime=15;audio.playbackRate=1.5;
          });
          const playerState=()=>player.evaluate(el=>({html:el.innerHTML,time:el.querySelector('audio').currentTime,rate:el.querySelector('audio').playbackRate,paused:el.querySelector('audio').paused,selected:el.querySelector('[data-speaker-selected]').checked}));
          const originalPlayer=await playerState(),beforeGeometry=mutations.length;
          const settle=()=>page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
          await player.evaluate(el=>el.style.height='260px');
          await page.setViewportSize({width:400,height:300});await settle();
          const tightMain=await page.locator('main').boundingBox(),tightPanel=await panel.boundingBox();
          assert(tightMain.height<60,'Fixture must reproduce a small main with expanded tracks, not enlarged text');
          assert(tightPanel.y>=12&&tightPanel.y+tightPanel.height<=288+1,'Tight panel must stay inside the viewport margins');
          const tightHeading=await page.locator('.sharing-dialog-heading').boundingBox(),tightFooter=await page.locator('.sharing-dialog-actions').boundingBox();
          assert(tightFooter.y-tightHeading.y-tightHeading.height>=44,'A high player must leave at least one usable control row between pinned edges');
          assert(tightPanel.y+tightPanel.height>tightMain.y+tightMain.height,'Only insufficient main space permits overlaying the player');
          const exposed=async (target,pinned=false)=>{
            await target.focus();await settle();
            assert(await target.evaluate((el,pinned)=>{
              const rect=el.getBoundingClientRect(),dialog=el.closest('dialog'),heading=dialog.querySelector('.sharing-dialog-heading').getBoundingClientRect(),footer=dialog.querySelector('.sharing-dialog-actions').getBoundingClientRect();
              const hit=document.elementFromPoint(rect.x+rect.width/2,rect.y+rect.height/2);
              return (hit===el||el.contains(hit))&&rect.y>=12&&rect.bottom<=innerHeight-12+1&&(pinned||(rect.y>=heading.bottom-1&&rect.bottom<=footer.y+1));
            },pinned),'Focused control must be unobscured and reachable by pointer');
            await target.click({trial:true});
          };
          await exposed(page.locator('[data-sharing-person]'));
          await exposed(page.locator('[data-sharing-access-list] .share-viewer-row').first().getByRole('button'));
          await exposed(lastAction);
          await exposed(page.locator('[data-summary-share-expiry]'));
          await exposed(page.locator('[data-summary-share-copy]'));
          await page.locator('[data-summary-share-copy]').click();
          await page.getByText('Ссылка скопирована',{exact:true}).waitFor();
          assert(await panel.evaluate(el=>el.scrollWidth<=el.clientWidth+1),'Tight viewport must not create horizontal overflow');
          assert(await panel.evaluate(el=>[...el.querySelectorAll('*')].every(child=>!['auto','scroll'].includes(getComputedStyle(child).overflowY)||child.scrollHeight<=child.clientHeight+1)),'Only the panel may scroll');
          await exposed(page.locator('[data-summary-share-close]'),true);
          assert.equal(mutations.length,beforeGeometry,'Placement, focus and copy must not change access');
          assert.deepEqual(await playerState(),originalPlayer,'Placement must preserve playback and expanded speaker tracks');
          // Changing track height without a window resize must also recompute placement.
          await player.evaluate(el=>el.style.height='40px');await settle();
          assert.equal(await panel.evaluate(el=>Number.parseFloat(el.style.maxHeight)),236,'Collapsing tracks must restore the main boundary without a window resize');
          await player.evaluate(el=>el.style.height='260px');await settle();
          assert.equal(await panel.evaluate(el=>Number.parseFloat(el.style.maxHeight)),276,'Expanding tracks must restore the viewport boundary without a window resize');
          await page.setViewportSize({width:480,height:800});await settle();
          await player.evaluate(el=>el.style.height='180px');await settle();
          const restoredMain=await page.locator('main').boundingBox(),restoredPanel=await panel.boundingBox();
          assert(restoredPanel.y+restoredPanel.height<=restoredMain.y+restoredMain.height+1,'Restoring space must restore above-player placement');
          assert.equal(await panel.evaluate(el=>Number.parseFloat(el.style.maxHeight)),Math.max(0,restoredMain.y+restoredMain.height-24));
          assert.deepEqual(await playerState(),originalPlayer);
          assert.equal(mutations.length,beforeGeometry);
        }
        const firstPending=page.locator('[data-sharing-access-list] .share-viewer-row').nth(1);
        assert((await firstPending.innerText()).includes('Просмотр встречи'));
        assert((await page.locator('[data-sharing-access-list]').innerText()).includes('Только итоги'));
        const cancel=page.getByRole('button',{name:'Отменить приглашение для '+invitations[1].display_label,exact:true});
        await cancel.focus();await cancel.press('Enter');
        await page.getByText('Приглашение отменено',{exact:true}).waitFor();
        assert.equal(invitations.length,pendingCount-1);
        assert.equal(await page.locator('[data-sharing-access-summary]').textContent(),`Вы · Доступ: 1 · Приглашения: ${pendingCount-1}`);
        assert.equal(await page.locator('[data-sharing-access-details]').evaluate(el=>el.open),true);
        assert.equal(mutations.length,beforeList+1);
        assert.equal(await page.locator('[data-summary-share-title]').evaluate(el=>el===document.activeElement),true);
        await page.locator('[data-summary-share-copy]').scrollIntoViewIfNeeded();
        const populatedCopy=await page.locator('[data-summary-share-copy]').boundingBox();
        assert(populatedCopy.y+populatedCopy.height<= (await page.locator('main').boundingBox()).height+1);
        await page.setViewportSize({width,height:680});
        await page.addStyleTag({content:'.summary-share-dialog {font-size:200%;}'});
        assert(await panel.evaluate(el=>el.scrollWidth<=el.clientWidth+1),'Populated panel must not overflow at 200% text');
        assert(await page.locator('[data-sharing-access-list] .share-viewer-row').evaluateAll(rows=>rows.every(row=>[...row.children].every(child=>child.scrollWidth<=child.clientWidth+1))),'Populated identities must not overflow at 200% text');
        await page.locator('[data-summary-share-copy]').scrollIntoViewIfNeeded();
        const shortCopy=await page.locator('[data-summary-share-copy]').boundingBox();
        const shortMain=await page.locator('main').boundingBox();
        assert(shortCopy.y>=0&&shortCopy.y+shortCopy.height<=shortMain.y+shortMain.height+1,'Copy remains reachable in a short window at 200% text');
        await page.setViewportSize({width,height:800});
      }
      accessFailed=true;
      await page.reload();await loadSharing();
      await page.getByText('Не удалось загрузить',{exact:true}).waitFor();
      assert.equal(await page.locator('[data-sharing-access-summary]').textContent(),'Не удалось загрузить');
      assert.equal(await page.locator('[data-share-status]').getAttribute('data-tone'),'error');
      accessFailed=false;generalFailed=true;
      await page.reload();await loadSharing();
      await page.getByText('Не удалось загрузить',{exact:true}).waitFor();
      assert.equal(await page.locator('[data-sharing-access-summary]').textContent(),'Не удалось загрузить','General-access failure must also end loading');
      assert.equal(await page.locator('[data-share-status]').getAttribute('data-tone'),'error');
      generalFailed=false;
      await page.reload();await loadSharing();
      await page.locator('[data-sharing-access-list] .share-viewer-row').first().waitFor({state:'attached'});
      assert.equal(await page.locator('[data-sharing-access-details]').evaluate(el=>el.open),false,'Opening afresh must collapse access management');
      if(useDialog&&width===1440){
        await page.evaluate(()=>{window.__grafConfirmManual=true;});
        await page.locator('[data-sharing-audience]:enabled').waitFor();
        await page.locator('[data-sharing-audience]').selectOption('link');
        const confirmDialog=page.locator('dialog[data-graf-confirm-dialog][open]');
        await confirmDialog.waitFor();
        await confirmDialog.locator('[data-confirm-cancel]').click();
        assert.equal(await confirmDialog.count(),0);
        assert.equal(await panel.evaluate(el=>el.open),true,'Real mouse click on GRAFConfirm must not dismiss parent sharing dialog');
        await page.evaluate(()=>{window.__grafConfirmManual=false;});
      }
      await page.getByText('Отправить итоги по почте',{exact:true}).click();
      await page.locator('[data-share-recipient-input]').fill('recipient@example.test');
      await page.locator('[data-summary-share-send]').click();
      await page.locator('[data-summary-share-result-title]').getByText('Итоги отправлены',{exact:true}).waitFor();
      assert.equal(await page.locator('[data-summary-share-copy]').isVisible(),false,'Pinned copy must be hidden while showing the delivery result');
      assert.deepEqual(errors,[],'Placement observers and interactions must not report browser errors');
      await page.close();
    }
    console.log('Owner sharing: explicit publication, stable copy, narrowed scope/roles, revoke, export restore, Escape/focus, populated 3/15, 320/390/480/1440 both themes, 200% text and tall-player 400x300 recovery PASS');
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
