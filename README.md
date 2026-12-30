### Hi, I'm Jerry

<a href="replay/galton.svg"><picture><source media="(max-width: 600px)" srcset="galton-phone.svg"><source media="(prefers-color-scheme: dark)" srcset="galton-dark.svg"><img src="galton-light.svg" width="100%" alt="A Galton board. One ball for each of my commits has fallen through twelve rows of pegs into thirteen bins, and the pile has the shape of a bell."></picture></a>

<sub><b>Galton board.</b> Every commit I make drops one ball, and twelve bits of its hash decide whether the ball goes left or right at each peg. Nobody arranges the pile, yet it settles into the binomial law, which de Moivre showed tends to the bell curve. The colour of a ball is the language that the commit changed most. <a href="replay/galton.svg">Replay</a></sub>

<a href="replay/walk.svg"><picture><source media="(max-width: 600px)" srcset="walk-phone.svg"><source media="(prefers-color-scheme: dark)" srcset="walk-dark.svg"><img src="walk-light.svg" width="100%" alt="A wandering line on a grid, sixteen steps for each of my commits, coloured by language. A ring marks the start and a dot the present position."></picture></a>

<sub><b>Drunkard's walk.</b> Each commit takes sixteen steps on a grid, and its hash chooses the direction of every one. No single step can be predicted, and yet after N steps the walker sits about √N from where it began. Einstein used this law in 1905 to explain why pollen grains jitter in still water, and Perrin then measured the jitter to count the molecules in a mole, which settled the argument over whether atoms are real. The same mathematics describes heat spreading through a metal and ink diffusing through water, which is why a walk that looks aimless is one of the most useful ideas in physics. It carries a small comfort as well, since Pólya proved in 1921 that a walker on a plane always finds the way home. <a href="replay/walk.svg">Replay</a></sub>

<p align="center"><a href="replay/circles.svg"><picture><source media="(max-width: 600px)" srcset="circles-phone.svg"><source media="(prefers-color-scheme: dark)" srcset="circles-dark.svg"><img src="circles-light.svg" width="440" alt="My week as a closed curve around a clock face of seven days, in bands coloured by language. A chain of turning circles traces a close copy of it."></picture></a></p>

<p align="center"><sub><b>My week in circles.</b> The shape shows how my commits fall across the hours of the week, and a chain of turning circles redraws it. Ptolemy predicted the planets with circles riding on circles, and Fourier later claimed that such a sum can fit any periodic curve. <a href="replay/circles.svg">Replay</a></sub></p>

<sub>The pictures are redrawn every day from my own commits by <a href="scripts/draw.py">a small script</a> in this repository.</sub>
