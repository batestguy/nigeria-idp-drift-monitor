(() => {
  const queue = document.querySelector('#queue');
  const controls = queue.querySelector('.filters');
  const search = controls.querySelector('input');
  const buttons = controls.querySelectorAll('button');
  const rows = queue.querySelectorAll('tbody tr');
  const empty = queue.querySelector('#empty');
  const status = queue.querySelector('[role=status]');
  let direction = 'all';

  function update() {
    const query = search.value.trim().toLowerCase();
    let count = 0;
    for (const row of rows) {
      row.hidden = !row.dataset.place.toLowerCase().includes(query)
        || (direction !== 'all' && row.dataset.direction !== direction);
      if (!row.hidden) count++;
    }
    for (const button of buttons) {
      button.setAttribute('aria-pressed', String(button.dataset.filter === direction));
    }
    status.textContent = count === rows.length ? count + ' pending' : count + ' of ' + rows.length + ' pending';
    empty.hidden = count !== 0;
  }
  search.addEventListener('input', update);
  for (const button of buttons) {
    button.addEventListener('click', () => {
      direction = button.dataset.filter;
      update();
    });
  }
  empty.querySelector('button').addEventListener('click', () => {
    direction = 'all';
    search.value = '';
    update();
    search.focus();
  });
  controls.hidden = false;
  update();
})();
