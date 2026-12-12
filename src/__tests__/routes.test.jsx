import React from 'react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { movedRoutes } from '../App';
import { visibleSections } from '../components/layout/navigation';

/**
 * Screens renamed to the market's words keep their old links working: a
 * bookmark to /rules or /team lands on the new path, keeping
 * anything after the old path, its query and its hash.
 */

function Where() {
  const location = useLocation();
  return <output data-testid="where">{`${location.pathname}${location.search}${location.hash}`}</output>;
}

function renderAt(path) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        {movedRoutes()}
        <Route path="*" element={<Where />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('renamed screens', () => {
  it.each([
    ['/rules', '/automations'],
    ['/team', '/members'],
  ])('redirects %s to %s', async (from, to) => {
    renderAt(from);
    expect(await screen.findByTestId('where')).toHaveTextContent(new RegExp(`^${to}$`));
  });

  it('keeps the sub-path, query and hash', async () => {
    renderAt('/rules/4/edit?tab=conditions#history');
    expect(await screen.findByTestId('where')).toHaveTextContent('/automations/4/edit?tab=conditions#history');
  });

  it('links to the new paths from the navigation', () => {
    const paths = visibleSections(() => true).flatMap((section) => section.items.map((item) => item.to));
    expect(paths).toEqual(expect.arrayContaining(['/assistants', '/automations', '/members']));
    expect(paths.filter((path) => ['/rules', '/team'].includes(path))).toEqual([]);
  });
});
