/**
 * @file
 * Adds the finished houses to the city and switches their lights.
 */

((Drupal, once) => {
  Drupal.behaviors.freeunitCity = {
    attach(context) {
      once('freeunit-city', '.freeunit-city', context).forEach((city) => {
        city.querySelectorAll('.freeunit-street').forEach((street) => {
          const done = Math.min(Number(street.dataset.done) || 0, 200);
          for (let i = 0; i < done; i++) {
            const house = document.createElement('li');
            house.className = 'freeunit-house freeunit-house--done';
            // The heading has the number already.
            house.setAttribute('aria-hidden', 'true');
            house.classList.toggle('freeunit-house--dark', Math.random() < 0.5);
            street.append(house);
          }
        });

        const houses = city.querySelectorAll('.freeunit-house--done');
        const still = window.matchMedia('(prefers-reduced-motion: reduce)');
        if (houses.length) {
          setInterval(() => {
            if (!still.matches && !document.hidden) {
              houses[Math.floor(Math.random() * houses.length)].classList.toggle(
                'freeunit-house--dark',
              );
            }
          }, 1500);
        }
      });
    },
  };
})(Drupal, once);
