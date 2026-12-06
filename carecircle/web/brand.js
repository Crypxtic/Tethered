// Brand art: the Constellation mark. Each person is a star and the tethers are the lines that
// make you a constellation. Standalone files of the mark live in /static/brand/.

export const LOGO = `<svg viewBox="0 0 32 32" aria-hidden="true"><path d="M6 22L14 9L26 14L22 26L6 22" fill="none" stroke="var(--text-3)" stroke-width="1.2"/><path d="M14 9L22 26" fill="none" stroke="var(--text-3)" stroke-width="1.2"/><circle cx="6" cy="22" r="2.2" fill="var(--series-1)"/><circle cx="14" cy="9" r="3" fill="var(--accent)"/><circle cx="26" cy="14" r="2.2" fill="var(--series-3)"/><circle cx="22" cy="26" r="2.2" fill="var(--series-4)"/></svg>`;

// sign-in illustration: you at the centre, your people around you
export const HERO = `<svg class="cs-hero" viewBox="0 0 440 260" role="img" aria-label="A constellation of people around you">
      <g class="cs-dust">${[[30,30],[400,24],[250,20],[420,140],[20,150],[160,250],[300,245],[130,120],[320,140],[60,250],[210,60],[380,250]].map(([x,y],i)=>`<circle cx="${x}" cy="${y}" r="${i%3?1:1.5}" style="animation-delay:${i*0.37}s"/>`).join("")}</g>
      <g class="cs-lines"><path d="M220 130L92 70M220 130L340 58M220 130L360 196M220 130L104 208M92 70L104 208M340 58L360 196"/></g>
      <g class="cs-stars">
        <circle class="me" cx="220" cy="130" r="9"/><circle cx="92" cy="70" r="5" style="animation-delay:.6s"/><circle cx="340" cy="58" r="5" style="animation-delay:1.3s"/><circle cx="360" cy="196" r="5" style="animation-delay:2s"/><circle cx="104" cy="208" r="5" style="animation-delay:2.6s"/></g>
      <g class="cs-labels"><text x="220" y="158" text-anchor="middle">you</text><text x="92" y="54" text-anchor="middle">Mom</text><text x="340" y="42" text-anchor="middle">Sam</text><text x="360" y="222" text-anchor="middle">Priya</text><text x="104" y="234" text-anchor="middle">Alex</text></g></svg>`;
