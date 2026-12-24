/**
 * @file
 * Draws the houses of the city and lets them live.
 *
 * The server says what is true with classes and data attributes. What this
 * script makes up is only decoration: the shapes, the snow, and which windows
 * of the finished houses are lit.
 */

((Drupal, once) => {
  const WARM = ['#c8553d', '#d9793d', '#b5446e', '#c9a03f'];
  const COOL = ['#52609c', '#46779c', '#64599c', '#4b7f8c'];

  // The poses of what moves in a house. The browser would have to repaint the
  // whole city for each frame of a smooth animation, so these move in steps.
  const POSES = {
    arm: ['', 'rotate(55deg)'],
    load: ['', 'translateY(5px)', 'translateY(10px)', 'translateY(16px)', 'translateY(10px)', 'translateY(5px)'],
    tree: ['', 'rotate(3deg)', '', 'rotate(-3deg)'],
    person: ['', '', '', 'translateX(-3px)', 'translateX(-9px)', 'translateX(-9px)', 'translateX(-3px)'],
    flag: ['', 'skewY(8deg)'],
  };

  const rect = (x, y, width, height, fill, more = '') =>
    `<rect x="${x}" y="${y}" width="${width}" height="${height}" fill="${fill}" ${more}/>`;
  const path = (d, fill, more = '') => `<path d="${d}" fill="${fill}" ${more}/>`;
  const light = (x, y, dark = false) =>
    `<rect class="light${dark ? ' is-dark' : ''}" x="${x}" y="${y}" width="6" height="6"/>`;

  // A roof over a house with its eaves at y, and the snow on it.
  const roof = (kind, y, fill) => {
    const shapes = [
      `M3 ${y}L18 ${y - 11}L33 ${y}Z`,
      `M4 ${y}V${y - 4}H32V${y}Z`,
      `M3 ${y}L9 ${y - 8}H27L33 ${y}Z`,
    ];
    const snow = [
      `M6 ${y - 2}L18 ${y - 11}L30 ${y - 2}L18 ${y - 8}Z`,
      `M4 ${y - 3}V${y - 6}H32V${y - 3}Z`,
      `M7 ${y - 5}L9 ${y - 9}H27L29 ${y - 5}Z`,
    ];
    return path(shapes[kind], fill) + path(snow[kind], '#eef3ff', 'class="snow"');
  };

  // Houses with people in them, waiting for a review.
  const ready = (n) => {
    const top = 34 - (n % 4) * 5;
    const wall = WARM[n % WARM.length];
    const bulbs = ['#ff5c5c', '#7ee081', '#5cc8ff', '#ffd166', '#ff8ad8'];
    return `
      <g class="smoke"><circle cx="27" cy="${top - 14}" r="2.5"/><circle cx="27" cy="${top - 14}" r="2.5"/><circle cx="27" cy="${top - 14}" r="2.5"/></g>
      ${rect(25, top - 12, 4, 12, '#7a3b31')}
      ${rect(5, top, 26, 60 - top, wall)}
      ${roof(n % 3, top, '#6d2f3a')}
      ${light(9, top + 5)}${light(21, top + 5)}
      ${
        n % 3
          ? ''
          : `<svg x="21" y="${top + 5}" width="6" height="6"><g class="person"><circle cx="3" cy="2.6" r="1.5" fill="#5b3a29"/>${rect(1, 4, 4, 3, '#5b3a29')}</g></svg>`
      }
      ${rect(15, 50, 6, 10, '#4a2430')}
      <g class="bulbs">${bulbs.map((c, i) => `<circle cx="${6 + i * 6}" cy="${top + (i % 2 ? 3 : 1.5)}" r="1.5" fill="${c}"/>`).join('')}</g>
      <g class="flag">${rect(5, top - 16, 1, 16, '#ddd')}${path(`M6 ${top - 16}h9l-2 3l2 3h-9Z`, '#ff3b3b')}</g>`;
  };

  // A building site: a wall that grows, a scaffold, a worker, some cranes.
  const draft = (n) => {
    const top = 48 - (n % 3) * 6;
    const crane = n % 4 === 0;
    return `
      ${rect(7, top, 22, 60 - top, '#7d86bd')}
      ${path(`M7 ${top + 5}h22M7 ${top + 10}h22M14 ${top}v5M22 ${top}v5M18 ${top + 5}v5`, 'none', 'stroke="#5b6496"')}
      ${path(`M4 ${top - 10}V60M32 ${top - 10}V60M3 ${top}H33`, 'none', 'stroke="#d9a441" stroke-width="1.5"')}
      ${path(`M3 ${top - 1}h30v-2h-30Z`, '#eef3ff', 'class="snow"')}
      <g class="smoke"><circle cx="27" cy="${top - 6}" r="2.5"/><circle cx="27" cy="${top - 6}" r="2.5"/><circle cx="27" cy="${top - 6}" r="2.5"/></g>
      <g class="bulbs">${WARM.map((c, i) => `<circle cx="${6 + i * 8}" cy="${top - 9}" r="1.5" fill="${c}"/>`).join('')}</g>
      <g class="flag">${rect(4, top - 20, 1, 12, '#ddd')}${path(`M5 ${top - 20}h9l-2 3l2 3h-9Z`, '#ff3b3b')}</g>
      ${
        crane
          ? `${path('M29 4V60M4 6H35M29 4L12 6', 'none', 'stroke="#ffb703" stroke-width="1.5"')}<g class="load">${path('M9 6V18', 'none', 'stroke="#cfd3ea" stroke-width="0.75"')}${rect(6, 18, 6, 4, '#c8553d')}</g>`
          : `<g>${rect(16, top - 6, 4, 6, '#2f6db3')}<circle cx="18" cy="${top - 8}" r="2" fill="#f2c79b"/>${path(`M15.5 ${top - 8.5}a2.5 2.5 0 0 1 5 0Z`, '#ffd166')}<g class="arm">${rect(10, top - 6, 7, 1.5, '#2f6db3')}${rect(9, top - 8, 2, 4, '#ddd')}</g></g>`
      }`;
  };

  // A garden where a house may stand one day.
  const plot = (n) => `
    <g class="tree">${rect(11, 48, 2, 12, '#6b4a34')}${path('M12 28L21 50H3Z', n % 2 ? '#4f8a4c' : '#6a994e')}${path('M12 28L15.5 36L12 34L8.5 36Z', '#eef3ff', 'class="snow"')}</g>
    ${path('M20 60v-7h2v7M25 60v-7h2v7M30 60v-7h2v7M19 55h14v1.5h-14Z', '#d8c3a5')}
    <g class="bulbs"><circle cx="10" cy="40" r="1.5" fill="#ff5c5c"/><circle cx="14" cy="44" r="1.5" fill="#5cc8ff"/><circle cx="8" cy="47" r="1.5" fill="#ffd166"/></g>`;

  // Finished: people live here, so windows go on and off.
  const done = (n) => {
    const top = 36 - (n % 5) * 5;
    let windows = '';
    for (let y = top + 5; y < 50; y += 10) {
      windows += light(9, y, Math.random() < 0.5) + light(21, y, Math.random() < 0.5);
    }
    return `
      ${rect(5, top, 26, 60 - top, COOL[(n * 3) % COOL.length])}
      ${roof((n + (n >> 2)) % 3, top, '#2f3766')}
      ${windows}${rect(15, 52, 6, 8, '#262c52')}`;
  };

  const draw = (house, inside) => {
    house.insertAdjacentHTML(
      'afterbegin',
      `<svg viewBox="0 0 36 60" aria-hidden="true" focusable="false">${inside}</svg>`,
    );
  };

  const CAR = (fill) =>
    `<svg viewBox="0 0 32 16" aria-hidden="true" focusable="false">${path('M2 11V7H8L11 2H22L26 7H30V11Z', fill)}${path('M12 3.5H16V7H10ZM17.5 3.5H21.5L24 7H17.5Z', '#cfe8ff')}<circle cx="9" cy="12" r="3" fill="#111"/><circle cx="24" cy="12" r="3" fill="#111"/><circle cx="30" cy="9" r="1" fill="#ffd166"/></svg>`;

  const build = (city) => {
    const streets = [...city.querySelectorAll('.freeunit-street')];
    streets.forEach((street) => {
      [...street.children].forEach((house, i) => {
        const name = house.querySelector('a').textContent;
        const n = Number(name.replace(/\D*(\d+).*/s, '$1')) || i;
        if (house.classList.contains('freeunit-house--draft')) {
          draw(house, draft(n));
        } else if (house.classList.contains('freeunit-house--plot')) {
          draw(house, plot(n));
        } else {
          draw(house, ready(n));
        }
      });
      const count = Math.min(Number(street.dataset.done) || 0, 200);
      for (let i = 0; i < count; i++) {
        const house = document.createElement('li');
        house.className = 'freeunit-house freeunit-house--done';
        // The heading has the number already.
        house.setAttribute('aria-hidden', 'true');
        draw(house, done(i));
        street.append(house);
      }
    });
    city.classList.add('is-drawn');

    // One car for the first request a minute, one more for every tenfold.
    const rate = Number(city.dataset.rate) || 0;
    if (streets.length && rate > 0) {
      const road = document.createElement('div');
      road.className = 'freeunit-road';
      road.setAttribute('aria-hidden', 'true');
      const cars = Math.min(6, 1 + Math.floor(Math.log10(Math.max(1, rate))));
      road.innerHTML = Array.from({ length: cars }, (_, i) =>
        CAR([...WARM, ...COOL][(i * 5) % 8]),
      ).join('');
      [...road.children].forEach((car, i) => {
        car.style.animationDuration = `${14 + i * 3}s`;
        car.style.animationDelay = `${-i * 5 - 3}s`;
        // Where a car stands when nothing moves.
        car.style.left = `${i * 3}rem`;
      });
      streets[0].after(road);
      const measure = () =>
        road.style.setProperty('--road', `${road.clientWidth + 20}px`);
      new ResizeObserver(measure).observe(road);
      measure();
    }

    let sky = '';
    for (let i = 0; i < 24; i++) {
      sky += `<i class="freeunit-star" style="left:${(i * 37) % 100}%;top:${((i * 23) % 60) / 10}rem"></i>`;
    }
    for (let i = 0; i < 18; i++) {
      sky += `<i class="freeunit-flake" style="left:${(i * 53) % 98}%;animation-duration:${14 + (i % 7) * 3}s;animation-delay:${-i * 2.3}s"></i>`;
    }
    const heaven = document.createElement('div');
    heaven.setAttribute('aria-hidden', 'true');
    heaven.innerHTML = sky;
    city.prepend(heaven);
  };

  // The sky follows the clock of the visitor, the snow the northern winter.
  const setSky = (city, now = new Date()) => {
    const hour = now.getHours();
    const night = hour < 7 || hour >= 20;
    const day = hour >= 9 && hour < 17;
    city.classList.toggle('is-day', day);
    city.classList.toggle('is-dusk', !day && !night);
    city.classList.toggle('is-winter', [11, 0, 1].includes(now.getMonth()));
  };

  const firework = (city) => {
    const x = 10 + Math.random() * 80;
    const color = ['#ffd166', '#ff5c8a', '#7ee081', '#5cc8ff'][Math.floor(Math.random() * 4)];
    for (let i = 0; i < 14; i++) {
      const spark = document.createElement('i');
      const angle = (i / 14) * 2 * Math.PI;
      spark.className = 'freeunit-spark';
      spark.style.cssText = `left:${x}%;top:2.5rem;background:${color};--x:${Math.cos(angle) * 3}rem;--y:${Math.sin(angle) * 3}rem`;
      spark.addEventListener('animationend', () => spark.remove());
      city.append(spark);
    }
  };

  const addSign = (city) => {
    const sign = document.createElement('p');
    sign.className = 'freeunit-sign';
    // A screen reader reads the link itself.
    sign.setAttribute('aria-hidden', 'true');
    const hint = Drupal.t('Point at a house to read its name.');
    sign.textContent = hint;
    const show = (event) => {
      const link = event.target.closest?.('.freeunit-house a');
      sign.textContent = link ? link.textContent : hint;
    };
    city.addEventListener('mouseover', show);
    city.addEventListener('focusin', show);
    [...city.querySelectorAll('.freeunit-street, .freeunit-road')].pop()?.after(sign);
  };

  Drupal.behaviors.freeunitCity = {
    attach(context) {
      const still = window.matchMedia('(prefers-reduced-motion: reduce)');
      once('freeunit-city', '.freeunit-city', context).forEach((city) => {
        build(city);
        addSign(city);
        setSky(city);

        const pause = document.createElement('button');
        pause.type = 'button';
        pause.className = 'freeunit-pause';
        pause.textContent = '❚❚';
        pause.setAttribute('aria-label', Drupal.t('Stop the movement in the city'));
        pause.setAttribute('aria-pressed', 'false');
        pause.addEventListener('click', () => {
          const paused = city.classList.toggle('is-paused');
          pause.setAttribute('aria-pressed', String(paused));
          pause.textContent = paused ? '▶' : '❚❚';
        });
        pause.hidden = still.matches;
        still.addEventListener('change', () => {
          pause.hidden = still.matches;
        });
        city.append(pause);

        new IntersectionObserver(([entry]) =>
          city.classList.toggle('is-away', !entry.isIntersecting),
        ).observe(city);

        const parts = Object.entries(POSES).flatMap(([name, poses]) =>
          [
            ...city.querySelectorAll(
              name === 'flag' ? '.is-broken .flag path' : `.freeunit-house .${name}`,
            ),
          ].map((element) => ({ element, poses, pose: 0 })),
        );
        const puffs = [...city.querySelectorAll('.is-busy .smoke circle')];
        const bulbs = [...city.querySelectorAll('.is-new .bulbs')];
        let active = [];

        let beat = 0;
        setInterval(() => {
          if (still.matches || document.hidden || city.matches('.is-paused, .is-away')) {
            return;
          }
          beat++;
          // Every beat one more part wakes up, and rests after a few rounds.
          if (parts.length) {
            const part = parts[Math.floor(Math.random() * parts.length)];
            if (!active.includes(part)) {
              part.pose = 0;
              active.push(part);
            }
          }
          active = active.filter((part) => {
            part.pose++;
            part.element.style.transform = part.poses[part.pose % part.poses.length];
            return part.pose < 12 || part.pose % part.poses.length;
          });
          puffs.forEach((puff, i) => {
            const step = (beat + i * 2) % 6;
            puff.style.transform = `translate(${step}px, ${-3 * step}px)`;
            puff.style.opacity = 0.8 - step * 0.13;
          });
          bulbs.forEach((string) => string.classList.toggle('is-odd'));
          const windows = city.querySelectorAll('.freeunit-house--done .light');
          if (windows.length) {
            windows[Math.floor(Math.random() * windows.length)].classList.toggle('is-dark');
          }
          if (Number(city.dataset.finished) > 0 && beat % 6 === 0) {
            firework(city);
          }
          if (beat % 100 === 0) {
            setSky(city);
          }
        }, 400);
      });
    },
  };
})(Drupal, once);
