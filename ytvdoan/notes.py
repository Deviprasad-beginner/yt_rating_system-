import os
from weasyprint import HTML

html_content = """
<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <title>Amines Cheat Sheet</title>
    <style>
        @page {
            size: A4;
            margin: 15mm 15mm;
            background-color: #fcfafc; /* very soft violet tint */
        }
        body {
            margin: 0;
            padding: 0;
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            color: #2d2a32;
            font-size: 11pt;
            line-height: 1.4;
        }
        *, *::before, *::after { box-sizing: border-box; }
        
        .header-banner {
            background-color: #4a235a;
            color: #ffffff;
            text-align: center;
            padding: 20px 15mm;
            margin: -15mm -15mm 20px -15mm;
            border-bottom: 4px solid #8e44ad;
        }
        h1 {
            margin: 0;
            font-size: 22pt;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 1px;
        }
        h2 {
            color: #4a235a;
            font-size: 16pt;
            border-left: 5px solid #8e44ad;
            padding-left: 10px;
            margin-top: 25px;
            margin-bottom: 15px;
            background-color: #f4ecf7;
            padding-top: 5px;
            padding-bottom: 5px;
        }
        .subtitle {
            font-style: italic;
            font-size: 11pt;
            color: #5b2c6f;
            margin-bottom: 10px;
            margin-top: -10px;
            display: block;
        }
        table {
            width: 100%;
            border-collapse: collapse;
            margin-bottom: 20px;
            background-color: #ffffff;
            box-shadow: 0 1px 3px rgba(0,0,0,0.1);
        }
        th, td {
            padding: 10px 12px;
            text-align: left;
            border: 1px solid #ebdef0;
            vertical-align: top;
        }
        th {
            background-color: #8e44ad;
            color: #ffffff;
            font-weight: 600;
            font-size: 11pt;
        }
        tr:nth-child(even) td {
            background-color: #fcf9fd;
        }
        .math {
            font-family: 'Times New Roman', serif;
            font-style: italic;
            font-weight: bold;
            color: #c0392b;
            white-space: nowrap;
        }
        .highlight {
            font-weight: 600;
            color: #27ae60;
        }
        .warning {
            font-weight: 600;
            color: #d35400;
        }
        .rule-box {
            background-color: #fff3cd;
            border-left: 4px solid #ffc107;
            padding: 8px 12px;
            margin: 10px 0;
            font-size: 10pt;
        }
    </style>
</head>
<body>

    <div class="header-banner">
        <h1>Organic Chemistry Cheat Sheet</h1>
        <div style="margin-top: 5px; font-size: 12pt;">Amines Formulation & Key Reagents</div>
    </div>

    <!-- AMINES PREP -->
    <h2>1. Preparation of Amines</h2>
    <span class="subtitle">Nomenclature: Alkanamine (IUPAC) / Alkylamine (Common)</span>
    <div class="rule-box">
        <strong>General structures:</strong> Primary (1&deg;): <span class="math">R-NH<sub>2</sub></span> | Secondary (2&deg;): <span class="math">R<sub>2</sub>NH</span> | Tertiary (3&deg;): <span class="math">R<sub>3</sub>N</span>
    </div>
    
    <table>
        <thead>
            <tr>
                <th style="width: 28%;">Goal (Starting Material)</th>
                <th style="width: 32%;">Reagents</th>
                <th style="width: 40%;">Key Result / Rule</th>
            </tr>
        </thead>
        <tbody>
            <tr>
                <td><strong>Nitro &rarr; Amine</strong></td>
                <td><span class="math">Sn/HCl</span> or <span class="math">Fe/HCl</span></td>
                <td><span class="math">Fe/HCl</span> is preferred (scrap iron + <span class="math">HCl</span> produces <span class="math">FeCl<sub>2</sub></span> which hydrolyzes to release <span class="math">HCl</span>).</td>
            </tr>
            <tr>
                <td><strong>Nitrile &rarr; Amine</strong></td>
                <td><span class="math">LiAlH<sub>4</sub></span> or <span class="math">H<sub>2</sub>/Ni</span></td>
                <td>Yields 1&deg; amine. (Mendius reduction if <span class="math">Na/C<sub>2</sub>H<sub>5</sub>OH</span> is used).</td>
            </tr>
            <tr>
                <td><strong>Amide &rarr; Amine</strong></td>
                <td><span class="math">LiAlH<sub>4</sub></span> then <span class="math">H<sub>2</sub>O</span></td>
                <td>Retains the same number of carbon atoms.</td>
            </tr>
            <tr>
                <td><strong>Hoffmann Bromamide Degradation</strong></td>
                <td><span class="math">Br<sub>2</sub> + NaOH</span> (or <span class="math">KOH</span>)</td>
                <td>Amide &rarr; 1&deg; Amine with <strong class="warning">ONE CARBON LESS</strong> than the parent amide.</td>
            </tr>
            <tr>
                <td><strong>Gabriel Phthalimide Synthesis</strong></td>
                <td>
                    1. <span class="math">KOH</span> (alc.)<br>
                    2. <span class="math">R-X</span><br>
                    3. <span class="math">NaOH</span> (aq)
                </td>
                <td>Produces <strong class="highlight">ONLY 1&deg; aliphatic amines</strong>.<br><span style="font-size: 9.5pt; color: #555;">(Cannot make aromatic amines because aryl halides do not undergo nucleophilic substitution easily).</span></td>
            </tr>
        </tbody>
    </table>

    <!-- AMINES REACTIONS -->
    <h2>2. Key Reactions & Identification Tests</h2>
    <table>
        <thead>
            <tr>
                <th style="width: 25%;">Reaction / Test</th>
                <th style="width: 35%;">Reagents</th>
                <th style="width: 40%;">Key Result / Rule</th>
            </tr>
        </thead>
        <tbody>
            <tr>
                <td><strong>Carbylamine Test</strong><br><span style="font-size:9pt; color:#555;">(Isocyanide test)</span></td>
                <td><span class="math">CHCl<sub>3</sub></span> + alc. <span class="math">KOH</span> + Heat</td>
                <td>Positive for <strong class="highlight">ONLY 1&deg; Amines</strong> (aliphatic and aromatic) &rarr; Produces foul-smelling isocyanide (<span class="math">R-NC</span>).</td>
            </tr>
            <tr>
                <td><strong>Nitrous Acid</strong><br><span style="font-size:9pt; color:#555;">(Aliphatic)</span></td>
                <td><span class="math">NaNO<sub>2</sub> + HCl</span> (<span class="math">HNO<sub>2</sub></span>)</td>
                <td>1&deg; Aliphatic &rarr; Yields Alcohol + brisk effervescence of <span class="math">N<sub>2</sub></span> gas.</td>
            </tr>
            <tr>
                <td><strong>Nitrous Acid</strong><br><span style="font-size:9pt; color:#555;">(Aromatic)</span></td>
                <td><span class="math">NaNO<sub>2</sub> + HCl</span> (0-5&deg;C)</td>
                <td>1&deg; Aromatic (Aniline) &rarr; Yields stable Diazonium Salt (<span class="math">Ph-N<sub>2</sub><sup>+</sup>Cl<sup>-</sup></span>).</td>
            </tr>
            <tr>
                <td><strong>Hinsberg Test</strong><br><span style="font-size:9pt; color:#555;">(Distinguishing 1&deg;, 2&deg;, 3&deg;)</span></td>
                <td><span class="math">C<sub>6</sub>H<sub>5</sub>SO<sub>2</sub>Cl</span><br><span style="font-size:9pt; color:#555;">(Benzenesulfonyl chloride)</span></td>
                <td>
                    <strong>1&deg;:</strong> Precipitate <strong class="highlight">soluble</strong> in alkali.<br>
                    <strong>2&deg;:</strong> Precipitate <strong class="warning">insoluble</strong> in alkali.<br>
                    <strong>3&deg;:</strong> No reaction.
                </td>
            </tr>
            <tr>
                <td><strong>Aniline Bromination</strong><br><span style="font-size:9pt; color:#555;">(Direct)</span></td>
                <td><span class="math">Br<sub>2</sub> / H<sub>2</sub>O</span> (aq)</td>
                <td>Highly activating <span class="math">-NH<sub>2</sub></span> group &rarr; 2,4,6-tribromoaniline (<strong>White precipitate</strong>).</td>
            </tr>
            <tr>
                <td><strong>Aniline Bromination</strong><br><span style="font-size:9pt; color:#555;">(Mono-substitution)</span></td>
                <td>
                    1. <span class="math">(CH<sub>3</sub>CO)<sub>2</sub>O</span> (Protection)<br>
                    2. <span class="math">Br<sub>2</sub> / CH<sub>3</sub>COOH</span><br>
                    3. <span class="math">H<sup>+</sup></span> or <span class="math">OH<sup>-</sup></span>
                </td>
                <td>Protects the <span class="math">-NH<sub>2</sub></span> group to prevent polysubstitution &rarr; Yields <em>p</em>-bromoaniline (major).</td>
            </tr>
            <tr>
                <td><strong>Acylation</strong></td>
                <td>Acid chloride (<span class="math">R-COCl</span>) or Anhydride</td>
                <td>1&deg; and 2&deg; amines react to form amides. (3&deg; amines do not react due to lack of replaceable H atom).</td>
            </tr>
        </tbody>
    </table>

</body>
</html>
"""

html_path = "/tmp/amines_cheat_sheet.html"
pdf_path = "/mnt/data/Amines_Cheat_Sheet.pdf"

with open(html_path, "w") as f:
    f.write(html_content)

HTML(filename=html_path).write_pdf(pdf_path)
print(f"PDF generated at {pdf_path}")