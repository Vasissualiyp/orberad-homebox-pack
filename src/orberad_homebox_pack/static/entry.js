// The page "Pack" and the row action "Pack here" on the rows of the Homebox page.

export function register(sdk) {
  sdk.points.contribute('core.pages', {
    id: 'homebox-pack',
    title: 'Pack',
    icon: { url: new URL('pack.svg', import.meta.url).href },
    route: '/app/x/homebox-pack',
    section: 'more',
    order: 52,
    load: () => import('./page.js').then((m) => m.createPackPage),
  });
  sdk.points.contribute('homebox.row_actions', {
    id: 'homebox-pack',
    label: 'Pack here',
    applies: (row) => row.type === 'location' || row.type === 'item',
    run: (row, ctx) => ctx.sdk.nav.go(`/app/x/homebox-pack/new/${row.type}/${row.id}`),
  });
}
