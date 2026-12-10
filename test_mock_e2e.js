const https = require('https');
function get(url) {
    return new Promise((resolve, reject) => {
        https.get(url, (res) => {
            let data = '';
            res.on('data', c => data += c);
            res.on('end', () => resolve(data));
        }).on('error', reject);
    });
}
function post(url, data) {
    return new Promise((resolve, reject) => {
        const req = https.request(url, { method: 'POST', headers: { 'Content-Type': 'application/json' } }, (res) => {
            let body = '';
            res.on('data', c => body += c);
            res.on('end', () => resolve(JSON.parse(body)));
        });
        req.on('error', reject);
        req.write(JSON.stringify(data));
        req.end();
    });
}
async function run() {
    console.log('1. Scraper scraping YouTube for "Machine Learning"...');
    const searchHtml = await get('https://www.youtube.com/results?search_query=machine+learning');
    const ids = [...new Set([...searchHtml.matchAll(/"videoId":"([a-zA-Z0-9_-]{11})"/g)].map(m => m[1]))].slice(0, 5);

    // Extractor
    const valid = [];
    for (const id of ids) {
        const watchHtml = await get('https://www.youtube.com/watch?v=' + id);
        const titleMatch = watchHtml.match(/<title>(.*?) - YouTube<\/title>/);
        const channelMatch = watchHtml.match(/"ownerChannelName":"([^"]+)"/);
        const apiMatch = watchHtml.match(/"INNERTUBE_API_KEY":"([^"]+)"/);
        if (!apiMatch) continue;

        const data = await post('https://www.youtube.com/youtubei/v1/player?key=' + apiMatch[1], {
            context: { client: { clientName: 'ANDROID', clientVersion: '20.10.38' } },
            videoId: id
        });
        const tracks = data.captions?.playerCaptionsTracklistRenderer?.captionTracks;
        if (!tracks) continue;

        const eng = tracks.find(c => c.languageCode === 'en' || c.name.runs[0].text.includes('English'));
        if (!eng) continue;

        const rawBody = await get(eng.baseUrl.replace('&fmt=srv3', '') + '&fmt=json3');
        const subData = JSON.parse(rawBody);
        let transcript = '';
        if (subData.events) {
            transcript = subData.events.map(e => e.segs ? e.segs.map(s => s.utf8).join('') : '').join(' ').replace(/\s+/g, ' ').trim();
        }
        if (transcript.length > 50) {
            valid.push({ id, title: titleMatch[1], channel: channelMatch[1], transcript });
        }
    }

    console.log('2. Successfully extracted ' + valid.length + ' transcripts completely client-side!');
    console.log('3. Bridging them to the local Nocturne API for Machine Learning analysis...');
    try {
        const httpGet = require('http');
        const req = httpGet.request('http://localhost:8000/score_batch', { method: 'POST', headers: { 'Content-Type': 'application/json' } }, res => {
            let b = '';
            res.on('data', c => b += c);
            res.on('end', () => console.log('\n============== FINAL RANKED RESULTS ==============\n', JSON.stringify(JSON.parse(b).results.map(r => `${r.title} by ${r.channel}: [Avg Score: ${((r.scores.conceptual_depth_score + r.scores.content_density_score + r.scores.domain_authenticity_score + r.scores.practical_actionability_score) / 4.0).toFixed(1)}/10]`), null, 2)));
        });
        req.write(JSON.stringify({ videos: valid }));
        req.end();
    } catch (e) {
        console.log('API Error:', e);
    }
}
run();
