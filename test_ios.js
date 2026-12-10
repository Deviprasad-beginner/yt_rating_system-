const https = require('https');

function post(url, data) {
    return new Promise((resolve, reject) => {
        const options = {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'User-Agent': 'com.google.ios.youtube/17.33.2 (iPhone14,3; U; CPU iOS 15_0_0 like Mac OS X)'
            }
        };

        const req = https.request(url, options, (res) => {
            let body = '';
            res.on('data', c => body += c);
            res.on('end', () => resolve({ body, status: res.statusCode }));
        });
        req.on('error', reject);
        req.write(JSON.stringify(data));
        req.end();
    });
}

async function testIOS() {
    const videoId = "JxgmHe2NyeY";
    console.log("Fetching IOS API...");

    const payload = {
        context: {
            client: {
                clientName: "IOS",
                clientVersion: "17.33.2",
                osName: "iOS",
                osVersion: "15.0.0",
                hl: "en"
            }
        },
        videoId: videoId
    };

    const res = await post('https://www.youtube.com/youtubei/v1/player', payload);
    console.log("STATUS:", res.status);

    if (res.status === 200) {
        const data = JSON.parse(res.body);
        let tracks = [];
        if (data.captions && data.captions.playerCaptionsTracklistRenderer) {
            tracks = data.captions.playerCaptionsTracklistRenderer.captionTracks;
        }

        console.log("Found tracks:", tracks ? tracks.length : 0);
        if (tracks && tracks.length > 0) {
            const ent = tracks.find(t => t.languageCode === 'en' || t.name.runs[0].text.includes('English'));
            if (ent) {
                console.log("EN URL:", ent.baseUrl);

                // test fetch the URL
                const httpsGet = require('https');
                const ures = await new Promise((resolve, reject) => {
                    httpsGet.get(ent.baseUrl + '&fmt=json3', (r) => resolve({ s: r.statusCode })).on('error', reject);
                });
                console.log("Subtitle STATUS:", ures.s);
            }
        } else {
            console.log("Keys:", Object.keys(data));
        }
    } else {
        console.log("ERROR BODY:", res.body.substring(0, 500));
    }
}

testIOS();
