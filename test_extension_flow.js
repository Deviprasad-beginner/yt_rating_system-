const https = require('https');
const fs = require('fs');

// Follow redirects manually
function get(url, maxRedirects = 5) {
    return new Promise((resolve, reject) => {
        const options = {
            headers: {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
                'Accept-Language': 'en-US,en;q=0.9'
            }
        };

        https.get(url, options, (res) => {
            // Handle redirects
            if (res.statusCode >= 300 && res.statusCode < 400 && res.headers.location) {
                if (maxRedirects <= 0) return reject(new Error('Too many redirects'));
                return get(res.headers.location, maxRedirects - 1).then(resolve, reject);
            }

            let data = '';
            res.on('data', c => data += c);
            res.on('end', () => {
                resolve({ body: data, status: res.statusCode, headers: res.headers });
            });
            res.on('error', reject);
        }).on('error', reject);
    });
}

const log = [];
function L(msg) { log.push(msg); }

(async function () {
    L("=== SEARCH ===");
    const search = await get('https://www.youtube.com/results?search_query=machine+learning');
    const ids = [...new Set([...search.body.matchAll(/"videoId":"([a-zA-Z0-9_-]{11})"/g)].map(m => m[1]))].slice(0, 5);
    L("IDs: " + JSON.stringify(ids));

    for (const id of ids) {
        L("\n=== VIDEO " + id + " ===");
        const watch = await get('https://www.youtube.com/watch?v=' + id);
        const watchHtml = watch.body;

        if (!watchHtml.includes('"captionTracks":[')) {
            L("SKIP: No captionTracks");
            continue;
        }

        const rawArrayStr = watchHtml.split('"captionTracks":')[1].split(']')[0] + ']';
        let tracks;
        try {
            tracks = JSON.parse(rawArrayStr);
        } catch (e) {
            L("PARSE FAIL: " + e.message);
            continue;
        }

        const engTrack = tracks.find(t => t.languageCode.includes('en'));
        if (!engTrack) {
            L("NO English track. Langs: " + tracks.map(t => t.languageCode).join(','));
            continue;
        }
        L("English track found, lang=" + engTrack.languageCode);

        let captionUrl = engTrack.baseUrl;
        captionUrl = captionUrl.replace(/(&fmt=[^&]+)/g, '') + '&fmt=json3';
        L("CAPTION URL: " + captionUrl);

        // Test with full redirect-following and status inspection
        const capResp = await get(captionUrl);
        L("STATUS: " + capResp.status);
        L("HEADERS: " + JSON.stringify(capResp.headers).substring(0, 300));
        L("BODY LENGTH: " + capResp.body.length);
        L("BODY PREVIEW: " + capResp.body.substring(0, 300));

        if (capResp.body.length > 10) {
            try {
                const data = JSON.parse(capResp.body);
                if (data.events) {
                    const text = data.events.map(e => e.segs ? e.segs.map(s => s.utf8).join('') : '').join(' ').trim();
                    L("TRANSCRIPT LENGTH: " + text.length);
                    L("=== SUCCESS ===");
                } else {
                    L("No events in JSON: " + Object.keys(data).join(','));
                }
            } catch (e) {
                L("BODY PARSE FAIL: " + e.message);
            }
        }

        break; // Test one video
    }

    fs.writeFileSync('diag_output.txt', log.join('\n'), 'utf8');
    console.log("Done. See diag_output.txt");
})();
