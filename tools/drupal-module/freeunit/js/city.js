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

  // The colour of the walls of a quarter, and its landmark: what stands on the
  // walls of its houses, which begin at y. A draft shows it as a dashed plan.
  const QUARTERS = {
    // A clock tower with a flat roof.
    core: {
      wall: '#c8553d',
      top: (y, n, fill) =>
        path(`M4 ${y}V${y - 3}H12V${y - 14}L18 ${y - 19}L24 ${y - 14}V${y - 3}H32V${y}Z`, fill) +
        `<circle class="detail" cx="18" cy="${y - 9}" r="3.5" fill="#f4f1de"/>${path(`M18 ${y - 11.5}V${y - 9}H20`, 'none', 'class="detail" stroke="#1a1d3a"')}` +
        path(`M12 ${y - 14}L18 ${y - 19}L24 ${y - 14}L18 ${y - 16}Z`, '#eef3ff', 'class="snow"'),
    },
    // A radio mast with waves.
    http: {
      wall: '#d98a3d',
      top: (y, n, fill) =>
        path(`M4 ${y}V${y - 4}H32V${y}Z`, fill) +
        path(`M14 ${y - 4}L18 ${y - 18}L22 ${y - 4}M15.5 ${y - 9}H20.5`, 'none', `stroke="${fill}" stroke-width="1.5"`) +
        path(`M14 ${y - 21}a5 5 0 0 0 0 6M22 ${y - 21}a5 5 0 0 1 0 6M11 ${y - 23}a8 8 0 0 0 0 10M25 ${y - 23}a8 8 0 0 1 0 10`, 'none', 'class="detail" stroke="#ffd166"') +
        path(`M4 ${y - 3}V${y - 6}H32V${y - 3}Z`, '#eef3ff', 'class="snow"'),
    },
    // A castle.
    tls: {
      wall: '#8f8a9c',
      top: (y, n, fill) =>
        path(`M3 ${y}V${y - 9}H8V${y - 5}H12V${y - 9}H16V${y - 5}H20V${y - 9}H24V${y - 5}H28V${y - 9}H33V${y}Z`, fill) +
        path(`M3 ${y - 8}V${y - 10}H8V${y - 8}ZM12 ${y - 8}V${y - 10}H16V${y - 8}ZM20 ${y - 8}V${y - 10}H24V${y - 8}ZM28 ${y - 8}V${y - 10}H33V${y - 8}Z`, '#eef3ff', 'class="snow"'),
    },
    // Gables of an old town, each in its own colour.
    languages: {
      wall: '#b5446e',
      walls: ['#b5446e', '#c9a03f', '#3f8f8a', '#7a5bb0'],
      top: (y, n, fill) => rect(25, y - 14, 4, 12, '#7a3b31') + roof(n % 2 ? 0 : 2, y, fill),
    },
    // An observatory.
    tests: {
      wall: '#4f9d69',
      top: (y, n, fill) =>
        path(`M6 ${y}a12 12 0 0 1 24 0Z`, fill) +
        path(`M19 ${y - 12}L26 ${y - 20}L29 ${y - 17}L23 ${y - 8}Z`, '#d9e4ea', 'class="detail"') +
        path(`M8.5 ${y - 7}a12 12 0 0 1 10 -5l-1 3a10 10 0 0 0 -9 2Z`, '#eef3ff', 'class="snow"'),
    },
    // A library with columns.
    docs: {
      wall: '#c9b18a',
      top: (y, n, fill) =>
        path(`M2 ${y}V${y - 3}L18 ${y - 13}L34 ${y - 3}V${y}Z`, fill) +
        path(`M7 ${y}V60M12 ${y}V60M24 ${y}V60M29 ${y}V60`, 'none', 'class="detail" stroke="#f4ead2" stroke-width="2"') +
        path(`M2 ${y - 3}L18 ${y - 13}L34 ${y - 3}L18 ${y - 10}Z`, '#eef3ff', 'class="snow"'),
    },
    // A factory with a saw-tooth roof.
    build: {
      wall: '#9c5a45',
      top: (y, n, fill) =>
        rect(26, y - 20, 5, 16, '#d8c3a5') +
        path(`M4 ${y}V${y - 9}L13 ${y - 3}V${y - 9}L22 ${y - 3}V${y - 9}L32 ${y - 3}V${y}Z`, fill) +
        path(`M4 ${y - 9}L13 ${y - 3}L4 ${y - 6}ZM13 ${y - 9}L22 ${y - 3}L13 ${y - 6}ZM22 ${y - 9}L32 ${y - 3}L22 ${y - 6}Z`, '#eef3ff', 'class="snow"'),
    },
    other: { wall: '#a0648c', top: (y, n, fill) => roof(n % 3, y, fill) },
  };

  // The sign at a house: the type of the change, if its title names one.
  const SIGNS = {
    fix: ['#e5383b', 'M-2 -2L2 2M2 -2L-2 2'],
    feature: ['#2b9348', 'M0 -2.6V2.6M-2.6 0H2.6'],
    cleanup: ['#3a6ea5', 'M-2.6 0H2.6'],
  };
  const badge = (kind, x, y) =>
    SIGNS[kind]
      ? `<g transform="translate(${x} ${y})"><circle r="4.5" fill="${SIGNS[kind][0]}" stroke="#fff"/>${path(SIGNS[kind][1], 'none', 'stroke="#fff" stroke-width="1.5"')}</g>`
      : '';

  const event = (y, bulbs) => `
    <g class="smoke">${`<circle cx="27" cy="${y - 14}" r="2.5"/>`.repeat(3)}</g>
    <g class="bulbs">${bulbs.map((c, i) => `<circle cx="${6 + i * 6}" cy="${y + (i % 2 ? 3 : 1.5)}" r="2" fill="${c}"/>`).join('')}</g>
    <g class="flag">${rect(5, y - 16, 1, 16, '#ddd')}${path(`M6 ${y - 16}h9l-2 3l2 3h-9Z`, '#ff3b3b')}</g>`;
  const BULBS = ['#ff5c5c', '#7ee081', '#5cc8ff', '#ffd166', '#ff8ad8'];

  // Houses with people in them, waiting for a review.
  const ready = (n, quarter, kind) => {
    const top = 34 - (n % 3) * 4;
    const { wall, walls = [wall], top: landmark } = QUARTERS[quarter];
    return `
      ${rect(5, top, 26, 60 - top, walls[n % walls.length])}
      ${landmark(top, n, '#5a2a3d')}
      ${light(9, top + 5)}${light(21, top + 5)}
      ${
        n % 3
          ? ''
          : `<svg x="21" y="${top + 5}" width="6" height="6"><g class="person"><circle cx="3" cy="2.6" r="1.5" fill="#5b3a29"/>${rect(1, 4, 4, 3, '#5b3a29')}</g></svg>`
      }
      ${rect(15, 50, 6, 10, '#4a2430')}
      ${badge(kind, 18, 44)}
      ${event(top, BULBS)}`;
  };

  // A building site: a wall that grows under the plan of the house, a
  // scaffold, and a worker or a crane.
  const draft = (n, quarter, kind) => {
    const top = 50 - (n % 3) * 4;
    const plan = 32;
    const { wall, walls = [wall], top: landmark } = QUARTERS[quarter];
    return `
      <g class="plan">${landmark(plan, n, 'none')}${path(`M5 ${plan}V60M31 ${plan}V60`, 'none')}</g>
      ${rect(7, top, 22, 60 - top, walls[n % walls.length])}
      ${path(`M7 ${top + 5}h22M14 ${top}v5M22 ${top}v5M18 ${top + 5}v5`, 'none', 'stroke="#1a1d3a" stroke-opacity="0.4"')}
      ${path(`M4 ${top - 10}V60M32 ${top - 10}V60M3 ${top}H33`, 'none', 'stroke="#d9a441" stroke-width="1.5"')}
      ${path(`M3 ${top - 1}h30v-2h-30Z`, '#eef3ff', 'class="snow"')}
      ${
        n % 4
          ? `<g>${rect(16, top - 6, 4, 6, '#2f6db3')}<circle cx="18" cy="${top - 8}" r="2" fill="#f2c79b"/>${path(`M15.5 ${top - 8.5}a2.5 2.5 0 0 1 5 0Z`, '#ffd166')}<g class="arm">${rect(10, top - 6, 7, 1.5, '#2f6db3')}${rect(9, top - 8, 2, 4, '#ddd')}</g></g>`
          : `${path('M29 4V60M4 6H35M29 4L12 6', 'none', 'stroke="#ffb703" stroke-width="1.5"')}<g class="load">${path('M9 6V18', 'none', 'stroke="#cfd3ea" stroke-width="0.75"')}${rect(6, 18, 6, 4, '#c8553d')}</g>`
      }
      ${badge(kind, 25, 55)}
      ${event(top - 10, BULBS)}`;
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

  // The same houses in three orders: by plan (the milestones, as the server
  // sent them), by part of the server, and by type of the task.
  const addViews = (city) => {
    const legend = city.querySelector('.freeunit-legend');
    const streets = [...city.querySelectorAll('.freeunit-street')];
    const names = { plan: {}, part: {}, task: {} };
    const homes = [];
    streets.forEach((street, i) => {
      names.plan[i] = street.dataset.name;
      street.querySelectorAll('.freeunit-quarter').forEach((quarter) => {
        if (quarter.dataset.done !== '0') {
          return;
        }
        names.part[quarter.dataset.quarter] = quarter.dataset.name;
        quarter.querySelectorAll('.freeunit-house').forEach((house) => {
          homes.push({
            house,
            list: house.parentNode,
            plan: String(i),
            part: quarter.dataset.quarter,
            task: house.dataset.marks.match(/kind-(\w+)/)[1],
          });
        });
      });
    });
    legend.querySelectorAll('[data-mark^="kind-"]').forEach((line) => {
      names.task[line.dataset.mark.slice(5)] = line.dataset.name;
    });
    const orders = {
      plan: Object.keys(names.plan),
      part: Object.keys(QUARTERS),
      task: Object.keys(names.task),
    };

    const other = document.createElement('div');
    streets.at(-1)?.after(other);
    const element = (tag, className, text = '') => {
      const node = document.createElement(tag);
      node.className = className;
      node.textContent = text;
      return node;
    };
    // The streets of a view, with the quarters inside by the second key.
    const show = (view, inner) => {
      other.replaceChildren();
      streets.forEach((street) => {
        street.hidden = view !== 'plan';
      });
      if (view === 'plan') {
        homes.forEach(({ house, list }) => list.append(house));
        return;
      }
      orders[view].forEach((key) => {
        const here = homes.filter((home) => home[view] === key);
        if (!here.length) {
          return;
        }
        const street = element('div', 'freeunit-street');
        street.append(element('h3', '', `${names[view][key]}: ${here.length}`));
        orders[inner].forEach((second) => {
          const group = here.filter((home) => home[inner] === second);
          if (!group.length) {
            return;
          }
          const color = view === 'part' ? key : second;
          const quarter = element('div', `freeunit-quarter freeunit-quarter--${color}`);
          const list = element('ul', '');
          list.append(...group.map((home) => home.house));
          quarter.append(element('h4', '', `${names[inner][second]}: ${group.length}`), list);
          street.append(quarter);
        });
        other.append(street);
      });
    };

    const bar = element('div', 'freeunit-views');
    bar.setAttribute('role', 'group');
    bar.setAttribute('aria-label', Drupal.t('Order of the houses'));
    [
      ['plan', 'part', Drupal.t('Plans: a street is a release')],
      ['part', 'plan', Drupal.t('Components: a street is a part of the server')],
      ['task', 'part', Drupal.t('Tasks: a street is a type of work')],
    ].forEach(([view, inner, text], i) => {
      const button = element('button', '', text);
      button.type = 'button';
      button.setAttribute('aria-pressed', String(!i));
      button.addEventListener('click', () => {
        [...bar.children].forEach((one) =>
          one.setAttribute('aria-pressed', String(one === button)),
        );
        show(view, inner);
        city.dispatchEvent(new Event('freeunit:view'));
      });
      bar.append(button);
    });
    legend.before(bar);
  };

  // Turns the lines of the legend into filters. One works at a time.
  const addFilters = (city) => {
    const legend = city.querySelector('.freeunit-legend');
    const houses = [...city.querySelectorAll('.freeunit-house[data-marks]')];
    const result = document.createElement('p');
    result.className = 'freeunit-result';
    result.setAttribute('role', 'status');
    const buttons = [];
    let current = null;
    const choose = (chosen) => {
      current = chosen;
      buttons.forEach((button) =>
        button.setAttribute('aria-pressed', String(button === chosen)),
      );
      houses.forEach((house) =>
        house.classList.toggle(
          'is-dim',
          Boolean(chosen) && !house.dataset.marks.split(' ').includes(chosen.dataset.mark),
        ),
      );
      city.querySelectorAll('.freeunit-quarter').forEach((quarter) =>
        quarter.classList.toggle(
          'is-dim',
          Boolean(chosen) && !quarter.querySelector('[data-marks]:not(.is-dim)'),
        ),
      );
      result.textContent = chosen
        ? Drupal.t('Lit: @count of @all houses. Press the same button again to light them all.', {
            '@count': chosen.dataset.count,
            '@all': houses.length,
          })
        : Drupal.t('All @all houses are lit. Press a line to light only its houses.', {
            '@all': houses.length,
          });
    };
    legend.querySelectorAll('[data-mark]').forEach((line) => {
      const { mark, count } = line.dataset;
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = line.textContent;
      button.dataset.mark = mark;
      button.dataset.count = count;
      button.disabled = count === '0';
      button.addEventListener('click', () =>
        choose(button.getAttribute('aria-pressed') === 'true' ? null : button),
      );
      const [group, name] = mark.split(/-(.*)/);
      let sample = '';
      if (group === 'state') {
        sample = { draft: draft(1, 'core'), ready: ready(1, 'core'), plot: plot(1) }[name];
      } else if (group === 'is') {
        sample = ready(1, 'other');
      } else if (SIGNS[name]) {
        sample = `<g transform="translate(18 40) scale(3.4)">${badge(name, 0, 0)}</g>`;
      } else if (group === 'kind' && QUARTERS[name]) {
        sample = ready(1, name);
      }
      if (sample) {
        const picture = document.createElement('span');
        picture.className = `freeunit-house freeunit-sample ${group === 'is' ? mark : ''}`;
        draw(picture, sample);
        button.prepend(picture);
      }
      line.replaceChildren(button);
      buttons.push(button);
    });
    // On a small screen the legend would hide the city.
    const details = document.createElement('details');
    const summary = document.createElement('summary');
    summary.textContent = Drupal.t('What the houses mean, and filters');
    details.open = window.matchMedia('(min-width: 48rem)').matches;
    legend.before(details);
    details.append(summary, legend);
    details.after(result);
    choose(null);
    city.addEventListener('freeunit:view', () => choose(current));
  };

  const build = (city) => {
    const streets = [...city.querySelectorAll('.freeunit-street')];
    city.querySelectorAll('.freeunit-quarter').forEach((quarter) => {
      const { quarter: name, done: finished } = quarter.dataset;
      quarter.querySelectorAll('.freeunit-house').forEach((house, i) => {
        const n = Number(house.textContent.replace(/\D*(\d+).*/s, '$1')) || i;
        const kind = house.dataset.marks.match(/kind-(\w+)/)[1];
        if (house.matches('.freeunit-house--draft')) {
          draw(house, draft(n, name, kind));
        } else if (house.matches('.freeunit-house--plot')) {
          draw(house, plot(n));
        } else {
          draw(house, ready(n, name, kind));
        }
      });
      const count = Math.min(Number(finished), 200);
      if (count) {
        // The name of the quarter has the number already.
        const list = document.createElement('ul');
        list.setAttribute('aria-hidden', 'true');
        for (let i = 0; i < count; i++) {
          const house = document.createElement('li');
          house.className = 'freeunit-house freeunit-house--done';
          draw(house, done(i));
          list.append(house);
        }
        quarter.append(list);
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
      streets[0].before(road);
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
      sign.textContent = link ? link.title : hint;
    };
    city.addEventListener('mouseover', show);
    city.addEventListener('focusin', show);
    city.append(sign);
  };

  Drupal.behaviors.freeunitCity = {
    attach(context) {
      const still = window.matchMedia('(prefers-reduced-motion: reduce)');
      once('freeunit-city', '.freeunit-city', context).forEach((city) => {
        build(city);
        addViews(city);
        addFilters(city);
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
              name === 'flag' ? '.is-broken .flag path' : `li.freeunit-house .${name}`,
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
