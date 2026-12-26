/* „‹ Haven” visszalépő (a home-common/ui/haven.js mintájára). A két címet a szerver tölti be a beállításból:
   a távoli címről érkezve a Haven távoli címe, különben az itthoni. Cím nélkül a gomb rejtve marad. */
(function () {
  var TAVOLI = '__TAVOLI__', OTTHON = '__OTTHON__';
  var cim = OTTHON;
  try { if (TAVOLI && new URL(TAVOLI).hostname === location.hostname) cim = TAVOLI; } catch (e) { /* hibás cím */ }
  function allit(a) { if (a && cim) a.href = cim; }
  Array.prototype.forEach.call(document.querySelectorAll('a[data-haven]'), allit);
  document.addEventListener('click', function (e) { allit(e.target.closest && e.target.closest('a[data-haven]')); }, true);
})();
