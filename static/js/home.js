// Animations de la page d'accueil (GSAP + ScrollTrigger)
// Le contenu reste visible si GSAP est indisponible ou si l'utilisateur préfère moins d'animations.
(function () {
    if (typeof gsap === 'undefined') return;
    var reduit = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reduit) return;

    gsap.registerPlugin(ScrollTrigger);
    document.documentElement.classList.add('js-anim');

    // --- Hero : entrée en séquence ---
    var tl = gsap.timeline({ defaults: { ease: 'power3.out' } });
    tl.from('.hero-logo', { scale: 0.4, rotation: -25, opacity: 0, duration: 0.9, ease: 'back.out(1.8)' })
      .from('.hero-eyebrow', { y: 16, opacity: 0, duration: 0.5 }, '-=0.4')
      .from('.hero-title .line > span', { yPercent: 110, duration: 0.9, stagger: 0.15 }, '-=0.3')
      .from('.hero-sub', { y: 20, opacity: 0, duration: 0.6 }, '-=0.4')
      .from('.hero-cta .btn', { y: 20, opacity: 0, duration: 0.5, stagger: 0.1 }, '-=0.3')
      .from('.hero-stats li', { y: 24, opacity: 0, duration: 0.5, stagger: 0.1 }, '-=0.2');

    // --- Hero : réseau et itinéraire animé ---
    var route = document.querySelector('.net-route');
    if (route) {
        var len = route.getTotalLength();
        gsap.set(route, { strokeDasharray: len, strokeDashoffset: len });
        gsap.to(route, { strokeDashoffset: 0, duration: 3, ease: 'power2.inOut', delay: 0.4 });
    }
    gsap.from('.net-nodes circle', { scale: 0, transformOrigin: '50% 50%', opacity: 0, duration: 0.6, stagger: 0.12, ease: 'back.out(2)', delay: 0.3 });
    gsap.from('.net-links path', { opacity: 0, duration: 1.5, stagger: 0.2 });
    gsap.to('.net-nodes circle', { y: '+=8', duration: 2.2, ease: 'sine.inOut', yoyo: true, repeat: -1, stagger: { each: 0.25, from: 'random' } });

    var pulse = document.querySelector('.net-pulse');
    if (pulse && route) {
        var pts = [[120, 540], [330, 380], [560, 450], [760, 260], [1010, 330], [1100, 140]];
        var ptl = gsap.timeline({ repeat: -1, repeatDelay: 0.6, delay: 3.4 });
        pts.slice(1).forEach(function (p) {
            ptl.to(pulse, { attr: { cx: p[0], cy: p[1] }, duration: 0.8, ease: 'power1.inOut' });
        });
        ptl.to(pulse, { opacity: 0, duration: 0.3 }).set(pulse, { attr: { cx: pts[0][0], cy: pts[0][1] }, opacity: 1 });
    }

    // Parallaxe douce du réseau selon la souris
    var hero = document.querySelector('.home-hero');
    if (hero) {
        hero.addEventListener('mousemove', function (e) {
            var r = hero.getBoundingClientRect();
            var x = (e.clientX - r.left) / r.width - 0.5;
            var y = (e.clientY - r.top) / r.height - 0.5;
            gsap.to('.hero-network', { x: x * -30, y: y * -20, duration: 1, ease: 'power2.out' });
            gsap.to('.hero-inner', { x: x * 10, y: y * 6, duration: 1, ease: 'power2.out' });
        });
    }

    // Compteurs
    document.querySelectorAll('[data-count]').forEach(function (el) {
        var cible = parseInt(el.getAttribute('data-count'), 10);
        var o = { v: 0 };
        gsap.to(o, { v: cible, duration: 1.6, delay: 1.2, ease: 'power1.out',
            onUpdate: function () { el.textContent = Math.round(o.v); } });
    });

    // Indicateur de défilement
    gsap.to('.scroll-hint span', { y: 10, opacity: 0.2, duration: 1, repeat: -1, yoyo: true, ease: 'sine.inOut' });

    // --- Révélations au défilement ---
    gsap.utils.toArray('.reveal').forEach(function (el) {
        gsap.from(el, { y: 40, opacity: 0, duration: 0.8, ease: 'power3.out', immediateRender: false,
            scrollTrigger: { trigger: el, start: 'top 88%', once: true } });
    });

    // Ligne du parcours
    gsap.from('.journey', { '--line': 0, duration: 1.4, ease: 'power2.out', immediateRender: false,
        scrollTrigger: { trigger: '.journey', start: 'top 80%', once: true } });

    // Cartes modules : apparition en cascade
    gsap.from('.card', { y: 50, opacity: 0, duration: 0.7, stagger: 0.08, ease: 'power3.out', immediateRender: false,
        scrollTrigger: { trigger: '.cards', start: 'top 82%', once: true } });

    // Cartes modules : inclinaison 3D au survol
    document.querySelectorAll('.card').forEach(function (card) {
        var rx = gsap.quickTo(card, 'rotationX', { duration: 0.4, ease: 'power2.out' });
        var ry = gsap.quickTo(card, 'rotationY', { duration: 0.4, ease: 'power2.out' });
        gsap.set(card, { transformPerspective: 700 });
        card.addEventListener('mousemove', function (e) {
            var r = card.getBoundingClientRect();
            ry(((e.clientX - r.left) / r.width - 0.5) * 8);
            rx(((e.clientY - r.top) / r.height - 0.5) * -8);
        });
        card.addEventListener('mouseleave', function () { rx(0); ry(0); });
    });

    // Flux méthode
    gsap.from('.flow-step b', { scale: 0, duration: 0.6, stagger: 0.15, ease: 'back.out(2)', immediateRender: false,
        scrollTrigger: { trigger: '.flow', start: 'top 80%', once: true } });

    // Défilement doux vers les ancres
    document.querySelectorAll('a[href^="#"]').forEach(function (a) {
        a.addEventListener('click', function (e) {
            var cible = document.querySelector(a.getAttribute('href'));
            if (!cible) return;
            e.preventDefault();
            cible.scrollIntoView({ behavior: 'smooth', block: 'start' });
        });
    });
})();
