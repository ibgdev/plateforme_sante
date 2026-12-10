// Scripts JavaScript communs : menu de navigation mobile
(function () {
    var bouton = document.querySelector('.nav-toggle');
    var nav = document.getElementById('nav-links');
    if (!bouton || !nav) return;
    bouton.addEventListener('click', function () {
        var ouvert = nav.classList.toggle('open');
        bouton.setAttribute('aria-expanded', ouvert ? 'true' : 'false');
    });
})();
