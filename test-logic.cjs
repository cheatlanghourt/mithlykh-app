const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync(__dirname+'/site/index.html','utf8');const script=html.split('<script>')[1].split('</script>')[0].split('\nrender();\nif(location.protocol')[0];
const elems=new Map();const element=()=>({addEventListener(){},classList:{add(){},remove(){},toggle(){}},setAttribute(){},focus(){}});const stored=new Map();const ctx=vm.createContext({console,structuredClone,Event,localStorage:{getItem:k=>stored.get(k),setItem:(k,v)=>stored.set(k,v)},window:{addEventListener(){}},document:{addEventListener(){},querySelector(s){if(!elems.has(s))elems.set(s,element());return elems.get(s)}}});
vm.runInContext(script,ctx);ctx.assert=assert;
vm.runInContext(`
assert.equal(EMOJI_DATA.length,3578);assert.equal(DATA_MAP.size,3578);for (const v of ['🇰🇭','👍🏽','❤️','👩‍💻','😂','🫶']) assert.ok(DATA_MAP.has(v));
assert.equal(ANIMATED.length,16);assert.equal(STICKERS.length,12);assert.equal(REACTIONS.length,12);
assert.equal(currentReaction({liked:true}),'👍');assert.equal(currentReaction({reaction:'❤️'}),'❤️');
assert.ok(rich('[[sticker:kh-hello]]').includes('ជម្រាបសួរ'));assert.ok(rich('[[animated:😍]]').includes('animated-glyph'));assert.equal(rich('<script>alert(1)</script>'),'&lt;script&gt;alert(1)&lt;/script&gt;');
let input={value:'AB',isConnected:true,maxLength:50,dispatchEvent(){}};picker={field:input,start:1,end:1};selectEmoji(emojiItem('❤️'));assert.equal(input.value,'A❤️B');assert.ok(state.emojiRecent.includes('❤️'));
assert.ok(postHTML({...seed.posts[0],reaction:'❤️'}).includes('Love'));assert.ok(postHTML(seed.posts[0]).includes('data-emoji="comment"'));
assert.equal(filteredPosts().length,2);feed='Following';state.following=['Sok Dara'];assert.equal(filteredPosts().length,1);feed='Local';state.location='Siem Reap';assert.equal(filteredPosts()[0].name,'Srey Nita');feed='For You';state.blocked=['Sok Dara'];assert.equal(filteredPosts().length,1);state.blocked=[];state.hideSamples=true;assert.equal(filteredPosts().length,0);state.hideSamples=false;
assert.ok(safeMedia('data:audio/webm;codecs=opus;base64,YQ=='));assert.ok(safeMedia('data:image/png;base64,YQ=='));assert.ok(!safeMedia('data:image/svg+xml;base64,YQ=='));assert.ok(!safeMedia('data:image/png;base64,YQ==" onerror="x'));assert.ok(!safeMedia('javascript:alert(1)'));
state.lang='km';assert.equal(label('Home'),'ទំព័រដើម');assert.ok(composer().includes('បង្ហោះ'));assert.ok(settingsHTML().includes('ភាសា'));state.lang='en';
state.stories=[{created:Date.now()-90000000},{created:Date.now()}];assert.equal(activeStories().length,1);assert.ok(persist());assert.equal(JSON.parse(localStorage.getItem('mithly-v1')).stories.length,2);
`,ctx);
console.log('PASS: emoji catalog, reactions, stickers, insertion, escaping, post rendering, feed filters, blocked/sample visibility, safe media validation, Khmer labels, story expiration, local persistence.');
