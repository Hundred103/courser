import { Component, input } from '@angular/core';

@Component({
  selector: 'app-loading-wheel',
  standalone: true,
  templateUrl: './loading-wheel.component.html',
  styleUrl: './loading-wheel.component.css',
})
export class LoadingWheelComponent {
  /** Accessible status text; shown visually only when `showLabel` is true. */
  readonly label = input('Ładowanie…');
  readonly showLabel = input(false);
  readonly compact = input(false);
}
