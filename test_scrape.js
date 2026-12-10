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
        const options = {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' }
        };
        const req = https.request(url, options, (res) => {
            let body = '';
            res.on('data', c => body += c);
            res.on('end', () => resolve(JSON.parse(body)));
        });
        req.on('error', reject);
        req.write(JSON.stringify(data));
        req.end();
    });
}

async function testNativeAPI(videoId) {
    console.log("Fetching API key for", videoId);
    const html = await get(`https://www.youtube.com/watch?v=${videoId}`);
    // extract api key
    const match = html.match(/"INNERTUBE_API_KEY":"([^"]+)"/);
    if (!match) return console.log("NO API KEY");
    const apiKey = match[1];

    console.log("API KEY:", apiKey);

    const payload = {
        context: {
            client: {
                clientName: "ANDROID",
                clientVersion: "20.10.38"
            }
        },
        videoId: videoId
    };

    console.log("POSTing to youtubei/v1/player...");
    const data = await post(`https://www.youtube.com/youtubei/v1/player?key=${apiKey}`, payload);

    const captions = data.captions?.playerCaptionsTracklistRenderer?.captionTracks;

    if (captions) {
        console.log(`Found ${captions.length} caption tracks.`);
        const eng = captions.find(c => c.languageCode === 'en' || c.name.runs[0].text.includes('English'));
        if (eng) {
            console.log("URL:", eng.baseUrl);

            // Try fetching the raw URL 
            const rawBody = await get(eng.baseUrl.replace('&fmt=srv3', ''));
            console.log("Raw Fetch Length:", rawBody.length);
            console.log("Raw snippet:", rawBody.substring(0, 100));
        }
    } else {
        console.log("No captions found.", Object.keys(data));
    }
}

testNativeAPI("JxgmHe2NyeY");
